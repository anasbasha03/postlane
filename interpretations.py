import psycopg
from psycopg.types.json import Jsonb

from schemas import (
    InterpretationPersistenceRequest,
    InterpretationReadResponse,
    InterpretationResponse,
)


class InterpretationEmailNotFoundError(Exception):
    """Raised when an email is unavailable to the resolved company."""


class InterpretationCategoryNotFoundError(Exception):
    """Raised when a category is unavailable to the resolved company."""


class InterpretationNotFoundError(Exception):
    """Raised when an email has no stored interpretation."""


def persist_interpretation(
    connection: psycopg.Connection,
    company_id: int,
    email_id: int,
    payload: InterpretationPersistenceRequest,
) -> InterpretationResponse:
    """Create or update the AI interpretation for one tenant-scoped email."""
    with connection.cursor() as cursor:
        # Locking the email row serializes concurrent interpretation writes for
        # this email without requiring a new database constraint.
        cursor.execute(
            """
            SELECT id,provider_spam
            FROM emails
            WHERE id = %s
                AND company_id = %s
            FOR UPDATE;
            """,
            (email_id, company_id),
        )
        email = cursor.fetchone()
        if email is None:
            raise InterpretationEmailNotFoundError

        cursor.execute(
            """
            SELECT c.id,c.system_role,r.archived_at
            FROM categories c LEFT JOIN category_rules r ON r.category_id=c.id AND r.company_id=c.company_id
            WHERE c.id = %s
                AND c.company_id = %s;
            """,
            (payload.category_id, company_id),
        )
        category = cursor.fetchone()
        if category is None or category['archived_at'] is not None or (category['system_role']=='spam') != email['provider_spam']:
            raise InterpretationCategoryNotFoundError

        cursor.execute(
            """
            SELECT id
            FROM ai_interpretations
            WHERE company_id = %s
                AND email_id = %s
            ORDER BY id
            LIMIT 1;
            """,
            (company_id, email_id),
        )
        existing_interpretation = cursor.fetchone()

        if existing_interpretation is None:
            cursor.execute(
                """
                INSERT INTO ai_interpretations (
                    company_id,
                    email_id,
                    category_id,
                    extracted_data,
                    classification_status
                )
                VALUES (%s, %s, %s, %s, %s)
                RETURNING
                    id AS interpretation_id,
                    email_id,
                    category_id,
                    extracted_data,
                    classification_status,
                    processed_at;
                """,
                (
                    company_id,
                    email_id,
                    payload.category_id,
                    Jsonb(payload.extracted_data),
                    payload.classification_status,
                ),
            )
        else:
            cursor.execute(
                """
                UPDATE ai_interpretations
                SET
                    category_id = %s,
                    extracted_data = %s,
                    classification_status = %s,
                    processed_at = CURRENT_TIMESTAMP
                WHERE id = %s
                    AND company_id = %s
                    AND email_id = %s
                RETURNING
                    id AS interpretation_id,
                    email_id,
                    category_id,
                    extracted_data,
                    classification_status,
                    processed_at;
                """,
                (
                    payload.category_id,
                    Jsonb(payload.extracted_data),
                    payload.classification_status,
                    existing_interpretation["id"],
                    company_id,
                    email_id,
                ),
            )

        interpretation = cursor.fetchone()

    return InterpretationResponse(**interpretation)


def get_interpretation(
    connection: psycopg.Connection,
    company_id: int,
    email_id: int,
) -> InterpretationReadResponse:
    """Read stored AI output only when its email belongs to the company."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id
            FROM emails
            WHERE id = %s
                AND company_id = %s;
            """,
            (email_id, company_id),
        )
        email = cursor.fetchone()
        if email is None:
            raise InterpretationEmailNotFoundError

        cursor.execute(
            """
            SELECT
                ai_interpretations.id AS interpretation_id,
                ai_interpretations.email_id,
                ai_interpretations.category_id,
                categories.name AS category,
                ai_interpretations.extracted_data,
                ai_interpretations.classification_status,
                ai_interpretations.processed_at
            FROM ai_interpretations
            JOIN categories
                ON categories.id = ai_interpretations.category_id
                AND categories.company_id = ai_interpretations.company_id
            WHERE ai_interpretations.company_id = %s
                AND ai_interpretations.email_id = %s
            ORDER BY ai_interpretations.id
            LIMIT 1;
            """,
            (company_id, email_id),
        )
        interpretation = cursor.fetchone()

    if interpretation is None:
        raise InterpretationNotFoundError

    return InterpretationReadResponse(**interpretation)
