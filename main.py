from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Path, status
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.responses import JSONResponse

from company_context import get_development_company_id
from authentication import router as authentication_router
from dashboard import router as dashboard_router, workflow_router
from outgoing import router as outgoing_router
from operations import router as operations_router
from email_display import router as email_display_router
from pathlib import Path as FilePath
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from database import DatabaseConfigurationError, get_db_connection
from ingestion import (
    EmailAccountNotFoundError,
    EmailIngestionConflictError,
    ingest_email,
)
from interpretations import (
    InterpretationCategoryNotFoundError,
    InterpretationEmailNotFoundError,
    InterpretationNotFoundError,
    get_interpretation,
    persist_interpretation,
)
from schemas import (
    CategoryResponse,
    CompanyResponse,
    EmailDetailResponse,
    EmailIngestionRequest,
    EmailIngestionResponse,
    EmailListItemResponse,
    HealthResponse,
    InterpretationPersistenceRequest,
    InterpretationReadResponse,
    InterpretationResponse,
)

app = FastAPI()
app.include_router(authentication_router)
app.include_router(dashboard_router)
app.include_router(workflow_router)
app.include_router(outgoing_router)
app.include_router(operations_router)
app.include_router(email_display_router)


@app.exception_handler(psycopg.Error)
@app.exception_handler(DatabaseConfigurationError)
async def database_error(request, error):
    return JSONResponse(status_code=503, content={"detail": "Database is temporarily unavailable."})


@app.middleware('http')
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Cache-Control'] = 'no-store'
    if request.url.path not in ('/docs', '/redoc', '/docs/oauth2-redirect'):
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; connect-src 'self'; frame-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    return response


FRONTEND = FilePath(__file__).resolve().parent / 'frontend' / 'dist'
if (FRONTEND / 'assets').is_dir():
    app.mount('/assets', StaticFiles(directory=FRONTEND / 'assets'), name='assets')


@app.get('/app', include_in_schema=False)
@app.get('/app/{path:path}', include_in_schema=False)
def dashboard_app(path: str = ''):
    if not (FRONTEND / 'index.html').is_file():
        raise HTTPException(503, 'Build the frontend first: npm run build in frontend.')
    return FileResponse(FRONTEND / 'index.html')


@app.exception_handler(RequestValidationError)
async def validation_error(request, error):
    # FastAPI's default validation response includes rejected input values.
    # Never echo a submitted password, even for an invalid login payload.
    if request.url.path == "/auth/login":
        return JSONResponse(status_code=422, content={"detail": "Invalid login request."})
    return await request_validation_exception_handler(request, error)


@app.get("/")
def root():
    return {"message": "AI Email Intelligence API is running"}


@app.get("/health", response_model=HealthResponse)
def health_check():
    """Confirm that the API application is running."""
    return {"status": "ok"}


@app.get('/health/ready')
def readiness():
    with get_db_connection() as connection:
        connection.execute('SELECT 1')
    return {'status':'ready'}


def database_unavailable(error: Exception) -> HTTPException:
    """Return a safe error response without leaking database details."""
    if isinstance(error, DatabaseConfigurationError):
        detail = "Database configuration is incomplete."
    else:
        detail = "Database is temporarily unavailable."

    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=detail,
    )


@app.get("/company", response_model=CompanyResponse)
def get_current_company(
    company_id: Annotated[int, Depends(get_development_company_id)],
):
    """Return the company resolved from the current tenant context."""
    try:
        with get_db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, name, created_at
                    FROM companies
                    WHERE id = %s;
                    """,
                    (company_id,),
                )
                company = cursor.fetchone()
    except (psycopg.Error, DatabaseConfigurationError) as error:
        raise database_unavailable(error) from error

    if company is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Current company was not found.",
        )

    return company


@app.get("/companies", response_model=list[CompanyResponse])
def get_companies(
    company_id: Annotated[int, Depends(get_development_company_id)],
):
    """Return only the company available to the current tenant context."""
    try:
        with get_db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, name, created_at
                    FROM companies
                    WHERE id = %s;
                    """,
                    (company_id,),
                )
                return cursor.fetchall()
    except (psycopg.Error, DatabaseConfigurationError) as error:
        raise database_unavailable(error) from error


@app.get("/categories", response_model=list[CategoryResponse])
def get_categories(
    company_id: Annotated[int, Depends(get_development_company_id)],
):
    """Return categories belonging only to the current company."""
    try:
        with get_db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id, name, created_at
                    FROM categories
                    WHERE company_id = %s
                    ORDER BY id ASC;
                    """,
                    (company_id,),
                )
                return cursor.fetchall()
    except (psycopg.Error, DatabaseConfigurationError) as error:
        raise database_unavailable(error) from error


@app.get("/emails", response_model=list[EmailListItemResponse])
def get_emails(
    company_id: Annotated[int, Depends(get_development_company_id)],
):
    """Return emails only for the resolved company context."""
    try:
        with get_db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT
                        emails.id,
                        emails.sender,
                        emails.subject,
                        categories.name AS category,
                        emails.received_at
                    FROM emails
                    LEFT JOIN categories
                        ON categories.id = emails.category_id
                        AND categories.company_id = emails.company_id
                    WHERE emails.company_id = %s
                    ORDER BY emails.received_at DESC;
                    """,
                    (company_id,),
                )
                return cursor.fetchall()
    except (psycopg.Error, DatabaseConfigurationError) as error:
        raise database_unavailable(error) from error


@app.get(
    "/categories/{category_id}/emails",
    response_model=list[EmailListItemResponse],
)
def get_category_emails(
    category_id: Annotated[int, Path(gt=0)],
    company_id: Annotated[int, Depends(get_development_company_id)],
):
    """Return emails for one category available to the current company."""
    try:
        with get_db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT id
                    FROM categories
                    WHERE id = %s
                        AND company_id = %s;
                    """,
                    (category_id, company_id),
                )
                category = cursor.fetchone()

                if category is None:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="Category was not found.",
                    )

                cursor.execute(
                    """
                    SELECT
                        emails.id,
                        emails.sender,
                        emails.subject,
                        categories.name AS category,
                        emails.received_at
                    FROM emails
                    JOIN categories
                        ON categories.id = emails.category_id
                        AND categories.company_id = emails.company_id
                    WHERE emails.company_id = %s
                        AND emails.category_id = %s
                    ORDER BY emails.received_at DESC;
                    """,
                    (company_id, category_id),
                )
                return cursor.fetchall()
    except (psycopg.Error, DatabaseConfigurationError) as error:
        raise database_unavailable(error) from error


@app.post("/emails/ingest", response_model=EmailIngestionResponse)
def ingest_email_endpoint(
    payload: EmailIngestionRequest,
    company_id: Annotated[int, Depends(get_development_company_id)],
):
    """Store one normalized external email for the resolved company."""
    try:
        with get_db_connection() as connection:
            return ingest_email(connection, company_id, payload)
    except EmailAccountNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Email account was not found.",
        ) from error
    except EmailIngestionConflictError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email could not be stored.",
        ) from error
    except (psycopg.Error, DatabaseConfigurationError) as error:
        raise database_unavailable(error) from error


@app.post(
    "/emails/{email_id}/interpretation",
    response_model=InterpretationResponse,
)
def persist_email_interpretation(
    email_id: Annotated[int, Path(gt=0)],
    payload: InterpretationPersistenceRequest,
    company_id: Annotated[int, Depends(get_development_company_id)],
):
    """Persist externally generated AI output for one tenant-scoped email."""
    try:
        with get_db_connection() as connection:
            return persist_interpretation(connection, company_id, email_id, payload)
    except InterpretationEmailNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Email was not found.",
        ) from error
    except InterpretationCategoryNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Category was not found.",
        ) from error
    except (psycopg.Error, DatabaseConfigurationError) as error:
        raise database_unavailable(error) from error


@app.get(
    "/emails/{email_id}/interpretation",
    response_model=InterpretationReadResponse,
)
def get_email_interpretation(
    email_id: Annotated[int, Path(gt=0)],
    company_id: Annotated[int, Depends(get_development_company_id)],
):
    """Return stored AI output for one email in the current company."""
    try:
        with get_db_connection() as connection:
            return get_interpretation(connection, company_id, email_id)
    except InterpretationEmailNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Email was not found.",
        ) from error
    except InterpretationNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Interpretation was not found.",
        ) from error
    except (psycopg.Error, DatabaseConfigurationError) as error:
        raise database_unavailable(error) from error


@app.get("/emails/{email_id}", response_model=EmailDetailResponse)
def get_email(
    email_id: Annotated[int, Path(gt=0)],
    company_id: Annotated[int, Depends(get_development_company_id)],
):
    """Return one email only when it belongs to the current company."""
    try:
        with get_db_connection() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT
                        emails.id,
                        emails.sender,
                        emails.subject,
                        emails.body,
                        categories.name AS category,
                        emails.received_at,
                        emails.thread_id,
                        emails.email_account_id,
                        emails.gmail_message_id
                    FROM emails
                    LEFT JOIN categories
                        ON categories.id = emails.category_id
                        AND categories.company_id = emails.company_id
                    WHERE emails.id = %s
                        AND emails.company_id = %s;
                    """,
                    (email_id, company_id),
                )
                email = cursor.fetchone()
    except (psycopg.Error, DatabaseConfigurationError) as error:
        raise database_unavailable(error) from error

    if email is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Email was not found.",
        )

    return email
