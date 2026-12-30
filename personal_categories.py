"""Personal inbox category preset. Uses existing tenant-scoped tables only."""
from psycopg.types.json import Jsonb
from system_categories import spam_category


JOB_FIELDS=['job_title','company','location','salary','application_status','job_link']
PERSONAL_CATEGORIES=[
    ('LinkedIn Jobs',
     'PURPOSE: LinkedIn messages whose main purpose is a concrete job opportunity, application or hiring step. '
     'INCLUDE vacancy alerts/recommendations, jobs matching saved searches, applications viewed/received/rejected, employer responses, '
     'recruiter or InMail messages actually discussing a role, hiring assessments, interview invitations and job offers delivered through LinkedIn. '
     'EXAMPLES: "New jobs for you", "Your application was viewed", "Interview for Software Engineer" and '
     'a recruiter proposing a specific opportunity belong HERE. A job alert is not itself an offer. '
     'SOURCE: Use sender address plus context; linkedin.com and its actual subdomains are platform indicators, not proof of authenticity. '
     'Include clearly forwarded LinkedIn notifications. A display name alone, incidental mention, shared LinkedIn URL or signature link '
     'in an otherwise unrelated email is insufficient. LinkedIn-delivered crypto/forex vacancies stay HERE rather than market-topic categories. '
     'EXCLUDE post impressions/analytics, profile views, connection invitations/acceptances, people suggestions, feed activity, general '
     'newsletters and account notices: use LinkedIn Notifications for those. A generic "you have a message" with no hiring context '
     'is not proof of a job opportunity. Use null for unknown job fields; missing fields alone do not mean needs_review.',JOB_FIELDS),
    ('LinkedIn Notifications',
     'PURPOSE: Non-job LinkedIn platform notifications and updates. INCLUDE post impressions/analytics, profile views/search appearances, '
     'connection invitations/acceptances, people suggestions, comments, reactions, endorsements, feed/network digests, non-recruiting '
     'messages, LinkedIn newsletters, Premium/billing, account/security and service notices. '
     'EXAMPLES: "Your posts got 29 impressions last week", "Someone viewed your profile", "Accepted your invitation", '
     '"Your post received a comment" and a generic "You have a new message" without hiring details belong HERE, not Others or LinkedIn Jobs. '
     'Use sender address plus content or a clearly forwarded LinkedIn notification; a display name, incidental brand mention or signature '
     'link alone is insufficient. Branding does not authenticate a sender. '
     'EXCLUDE vacancies, applications, recruiter discussions about roles, interviews and offers: use LinkedIn Jobs even if their delivery '
     'format says notification. For a mixed digest, follow the main purpose; a passing job link does not turn a general feed digest into a job alert. '
     'Do not invent a job to fill job fields. Extract only notification_type, or null if unknown.', ['notification_type']),
    ('Indeed Jobs',
     'PURPOSE: All Indeed-origin messages, not only new vacancies. INCLUDE job alerts/recommendations, saved searches, application '
     'acknowledgements or status, employer/recruiter replies delivered through Indeed, assessments, interview notifications, '
     'resume/profile suggestions, career digests and Indeed account/security/service updates. '
     'EXAMPLES: "Jobs matching your search", "Your application was viewed" and "An employer sent you a message" fit when the source is Indeed. '
     'Use sender address and consistent content; indeed.com and its actual subdomains are indicators, not authentication guarantees. '
     'Clearly forwarded Indeed messages qualify; an unrelated email merely mentioning Indeed or linking to it does not. '
     'Indeed-delivered jobs in crypto/forex stay HERE rather than a market-topic category. Direct employer/other-job-board mail '
     'with no platform connection goes to Others. Missing job details are null, not invented and not automatically needs_review.',JOB_FIELDS),
    ('Crypto Related',
     'PURPOSE: The main content concerns cryptocurrencies, tokens, blockchain, Web3, exchanges or crypto trading. '
     'INCLUDE Bitcoin/Ethereum/altcoin market news, exchange account/deposit/withdrawal updates, crypto security incidents, '
     'wallets, airdrops, staking, DeFi, crypto education, trading newsletters, promotions and price alerts. '
     'Examples mentioning Binance/BingX or a BTC/USDT market belong here when crypto is the actual topic; a dollar quote does not make it Forex. '
     'SOURCE OVERRIDES: LinkedIn hiring messages go to LinkedIn Jobs; other LinkedIn updates go to LinkedIn Notifications. '
     'Indeed platform messages go to Indeed Jobs. FundedNext-focused messages go to FundedNext. '
     'EXCLUDE ordinary currency-pair forex trading and job applications merely involving a crypto company; direct recruiting without '
     'a LinkedIn/Indeed source belongs in Others. For mixed market content, use the dominant topic; if genuinely unclear, mark needs_review. '
     'Classify the subject matter, not whether a financial claim is true; never give trading advice.',
     ['topic','platform','asset']),
    ('Forex Related',
     'PURPOSE: The main content concerns foreign-exchange/currency trading. INCLUDE currency pairs such as EUR/USD or GBP/JPY, '
     'forex brokers and trading accounts, market analysis, economic-calendar impact on currencies, signals, trading-platform updates, '
     'forex education, webinars and non-FundedNext forex prop-firm offers. '
     'EXAMPLES: "EUR/USD outlook", "Forex trading webinar" and a broker margin/account notice fit when forex is the context. '
     'A salary, invoice, travel exchange rate or an isolated dollar amount is NOT by itself forex-trading content. '
     'SOURCE OVERRIDES: LinkedIn hiring messages go to LinkedIn Jobs, other LinkedIn updates to LinkedIn Notifications, '
     'and Indeed messages to Indeed Jobs. FundedNext-focused messages go to FundedNext. '
     'Primarily Bitcoin/crypto trading belongs in Crypto Related, even when quoted in USD. A direct job application for a forex business '
     'belongs in Others unless LinkedIn/Indeed delivered it. Use the dominant market topic; genuine ambiguity can need_review.',
     ['topic','platform','currency_pair']),
    ('FundedNext',
     'PURPOSE: Messages from or primarily about the FundedNext service. INCLUDE challenge purchases/results, evaluations, funded '
     'accounts, credentials/account notices, trading objectives/rules, resets, breaches, payout/profit-share requests or confirmations, '
     'support replies, promotions, discounts, competitions, education and FundedNext account/security announcements. '
     'EXAMPLES: "Your FundedNext challenge is ready", "Payout approved" in a FundedNext conversation and "FundedNext discount" fit HERE. '
     'PRECEDENCE: This specific brand bucket wins over general Forex Related or Crypto Related when FundedNext is the main context. '
     'LinkedIn hiring messages still belong in LinkedIn Jobs, non-job LinkedIn updates in LinkedIn Notifications and Indeed messages in Indeed Jobs. '
     'A passing FundedNext mention, affiliate signature '
     'or comparison within unrelated material does not establish this category. Sender branding is not proof of authenticity. '
     'Only extract account references/deadlines actually present; unknown values are null.',
     ['topic','account_reference','action_required','deadline']),
    ('Others',
     'FALLBACK ONLY: Use when no other configured non-Spam category fits. INCLUDE direct employer/recruiter applications and '
     'interviews not connected to LinkedIn/Indeed, other job boards, friends, shopping, banking, general personal correspondence '
     'and newsletters unrelated to crypto, forex or FundedNext. '
     'MANDATORY EXCLUSIONS: LinkedIn vacancies, applications and actual hiring messages are LinkedIn Jobs. LinkedIn post impressions/analytics, '
     'profile views, connection updates, feed digests and account messages are LinkedIn Notifications, even without a vacancy. '
     'Indeed non-vacancy platform updates are Indeed Jobs. '
     'Do not choose Others just because job_title/company/location are absent. First check platform origin, then FundedNext, '
     'then the dominant crypto/forex topic. Mere mentions or signature links do not establish a platform category. '
     'A genuine fallback can be classified normally; needs_review is for real category/intent ambiguity, not missing extraction fields. '
     'Do not invent a Spam decision: provider Spam is handled separately.',[]),
    ('Spam',
     'GMAIL-PROVIDER ONLY: This bucket follows the actual Gmail Spam/Junk label, not the subject, sender name or AI judgement. '
     'A personal test email titled "Spam" or saying "send me money" does not automatically receive a Gmail Spam label. '
     'Never select this category in the AI response; it is excluded from the AI category list. Suspicious-looking Inbox mail '
     'still follows the eligible topic/fallback rules and is not a declaration that the mail is safe. To change provider Spam status, use Gmail.',[]),
]


def apply_personal_categories(connection, company_id, *, archive_existing=False, workspace_name=None):
    """Configure categories, preserving email assignments, IDs and other tenants."""
    if not connection.execute('SELECT id FROM companies WHERE id=%s FOR UPDATE',(company_id,)).fetchone():
        raise ValueError('Workspace was not found.')
    existing=connection.execute('SELECT id,name,system_role FROM categories WHERE company_id=%s FOR UPDATE',(company_id,)).fetchall()
    desired={name.casefold() for name,_,_ in PERSONAL_CATEGORIES}
    by_name={}
    for category in existing:
        key=category['name'].casefold()
        if key in desired and key in by_name:
            raise ValueError('Ambiguous category names; review them before applying the preset.')
        by_name[key]=category
    categories=[]
    for name,description,fields in PERSONAL_CATEGORIES:
        if name=='Spam':
            category_id=spam_category(connection,company_id)
            connection.execute('UPDATE categories SET name=%s WHERE company_id=%s AND id=%s',(name,company_id,category_id))
        else:
            category=by_name.get(name.casefold())
            if category and category['system_role'] is not None:
                raise ValueError('A provider-managed category cannot be repurposed.')
            if category:
                category_id=category['id']
                connection.execute('UPDATE categories SET name=%s WHERE company_id=%s AND id=%s',(name,company_id,category_id))
            else:
                category_id=connection.execute('INSERT INTO categories(company_id,name) VALUES (%s,%s) RETURNING id',(company_id,name)).fetchone()['id']
        connection.execute('''INSERT INTO category_rules(category_id,company_id,description,extraction_fields,archived_at)
            VALUES (%s,%s,%s,%s,NULL) ON CONFLICT(category_id) DO UPDATE SET
            description=excluded.description,extraction_fields=excluded.extraction_fields,archived_at=NULL''',
            (category_id,company_id,description,Jsonb(fields)))
        categories.append({'id':category_id,'name':name})
    if archive_existing:
        connection.execute('''INSERT INTO category_rules(category_id,company_id,archived_at)
            SELECT id,company_id,CURRENT_TIMESTAMP FROM categories
            WHERE company_id=%s AND system_role IS NULL AND NOT (id=ANY(%s))
            ON CONFLICT(category_id) DO UPDATE SET archived_at=coalesce(category_rules.archived_at,excluded.archived_at)''',
            (company_id,[category['id'] for category in categories]))
    if workspace_name:
        connection.execute('UPDATE companies SET name=%s WHERE id=%s',(workspace_name,company_id))
    return categories


def update_personal_descriptions(connection, company_id, *, create_notifications=False):
    """Refresh instructions; optionally add Notifications without resetting existing data."""
    rows=connection.execute('''SELECT c.id,c.name,c.system_role,r.archived_at FROM categories c
        JOIN category_rules r ON r.company_id=c.company_id AND r.category_id=c.id
        WHERE c.company_id=%s FOR UPDATE OF c,r''',(company_id,)).fetchall()
    desired={name:description for name,description,_ in PERSONAL_CATEGORIES}
    selected={row['name']:row for row in rows if row['name'] in desired}
    missing=set(desired)-set(selected)
    allowed_missing={'LinkedIn Notifications'} if create_notifications else set()
    if missing-allowed_missing or any(row['archived_at'] for row in selected.values()):
        raise ValueError('Expected the active personal categories; no instructions changed.')
    if any((row['system_role']=='spam')!=(name=='Spam') for name,row in selected.items()):
        raise ValueError('Provider category roles do not match the personal preset.')
    if 'LinkedIn Notifications' in missing:
        name='LinkedIn Notifications'
        category_id=connection.execute('INSERT INTO categories(company_id,name) VALUES (%s,%s) RETURNING id',(company_id,name)).fetchone()['id']
        fields=next(fields for title,_,fields in PERSONAL_CATEGORIES if title==name)
        connection.execute('INSERT INTO category_rules(category_id,company_id,description,extraction_fields) VALUES (%s,%s,%s,%s)',
            (category_id,company_id,desired[name],Jsonb(fields)))
        selected[name]={'id':category_id,'name':name,'system_role':None,'archived_at':None}
    for name,description in desired.items():
        connection.execute('UPDATE category_rules SET description=%s WHERE company_id=%s AND category_id=%s',
            (description,company_id,selected[name]['id']))
    return list(desired)
