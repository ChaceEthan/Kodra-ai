"""Kodra training scale-up dataset builder (torch-free, deterministic).

Builds chat-format JSONL from Kodra-owned, curated sources only:
knowledge/*.json (58 verified entries), templates/*/manifest.json, and the
synthetic tool-calling generator (datasets/tool_dataset.py, scalable to the
50k-example Track A target). No customer code, no secrets: every record is
secret-scanned and license-tagged, deduped by normalized-content hash, and
split train/val/test deterministically by hash (no leakage of duplicates).
"""
from __future__ import annotations
import hashlib, json, re
from pathlib import Path

ALLOWED_LICENSES = {"Kodra-original", "MIT", "Apache-2.0", "BSD", "ISC", "CC0", "Unlicense"}
SECRET_RE = re.compile(r"(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|postgres://[^:]+:[^@]+@)")

def _hash(text: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", text.strip().lower()).encode()).hexdigest()

def _split(h: str) -> str:
    n = int(h[:8], 16) % 100
    return "train" if n < 90 else ("val" if n < 95 else "test")

def _record(task_type, user, assistant, source, license_="Kodra-original", step=None):
    if license_ not in ALLOWED_LICENSES:
        return None
    blob = user + "\n" + assistant
    if SECRET_RE.search(blob) or not user.strip() or not assistant.strip():
        return None
    h = _hash(blob)
    rec = {"id": h[:16], "task_type": task_type, "source": source, "license": license_,
           "split": _split(h),
           "messages": [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]}
    if step is not None:
        rec["step"] = step
    return rec

# Exact prefix the B4 full-eval cell puts before each GitHub Fix prompt.
# Training user text must match it, or the model never sees the eval format.
PROTOCOL = ('Follow the Kodra agent protocol: one JSON tool call per step, '
            'read before edit, run tests after edit, finish with {"final": ...}.')

def _valid_step(text: str, taught_tools) -> bool:
    """Assistant turn must be ONLY one JSON tool call or {"final": ...}."""
    try:
        obj = json.loads(text)
    except ValueError:
        return False
    if not isinstance(obj, dict):
        return False
    if "final" in obj:
        return bool(str(obj["final"]).strip())
    return obj.get("tool") in taught_tools and isinstance(obj.get("args"), dict)

def _tool_records(ex, taught_tools):
    """One record per assistant step of a synthetic trajectory.

    B4 HOLD root cause (2026-12-28): the old builder stored str(ex) -- the
    ToolExample dataclass repr -- as the assistant message and omitted the
    task from the user message, so the model learned to emit ToolExample(...)
    text (JSON validity 0.0, tool match 0.0). Now: user = PROTOCOL + task
    (exactly the B4 prompt for step 0; later steps append prior assistant
    JSON + observations as history), assistant = only that step's JSON.
    """
    records, history, step = [], [], 0
    for role, text in ex.turns:
        if role == "assistant":
            if _valid_step(text, taught_tools):
                user = f"{PROTOCOL}\nTask: {ex.task}"
                if history:
                    user += "\n\nPrevious steps:\n" + "\n".join(history)
                r = _record("github_fix", user, text,
                            f"synthetic:tool_dataset:{ex.category}", step=step)
                if r:
                    r["first"] = not history
                    records.append(r)
            history.append(f"Assistant: {text}")
            step += 1
        else:
            history.append(text)
    return records

def _direct_first_step_records():
    """Generic first-tool templates (varied files/functions/phrasings).

    Teaches the common first move -- read a named file, search for a
    definition, list the project, run the tests -- without copying any
    scaleup_eval prompt verbatim (no eval leakage; a test asserts that).
    """
    files = ["calc.py", "app.py", "main.py", "utils.py", "shop.py",
             "auth.py", "parser.py", "models.py", "routes.py", "helpers.py",
             "src/app.py", "src/auth.py", "lib/utils.py", "core/engine.py"]
    funcs = ["authenticate", "parse_config", "send_email", "render_page", "add",
             "discount", "validate_user", "load_data", "save_record", "slugify"]
    read_phrases = ["Fix the bug in {f}.", "There is a bug in {f}; fix it.",
                    "Users report wrong results from {f}. Fix it.",
                    "Debug {f} and fix the problem."]
    search_phrases = ["Find where the {fn} function is defined.",
                      "Where is {fn} defined?",
                      "Locate the definition of {fn}."]
    list_phrases = ["List the files in this project.",
                    "What files does this project contain?",
                    "Show me the project structure.",
                    "Explore the workspace and list its main files."]
    test_phrases = ["Run the tests and tell me what fails.",
                    "Run the test suite and report any failures.",
                    "Check whether the tests pass."]
    records = []
    def add(task, tool, args, rationale):
        r = _record("github_fix", f"{PROTOCOL}\nTask: {task}",
                    json.dumps({"tool": tool, "args": args, "rationale": rationale}),
                    "synthetic:direct_first_step", step=0)
        if r:
            r["first"] = True
            records.append(r)
    for f in files:
        for p in read_phrases:
            add(p.format(f=f), "read_file", {"relative_path": f},
                "Read the named file before editing.")
    for fn in funcs:
        for p in search_phrases:
            add(p.format(fn=fn), "search_code", {"pattern": f"def {fn}"},
                "Locate the function definition.")
    for p in list_phrases:
        add(p, "list_directory", {"relative_path": "."},
            "See the workspace layout first.")
    for p in test_phrases:
        add(p, "run_tests", {"test_path": "tests/"},
            "Run the test suite and report failures.")
    return records

# --- Ask/Build expansion (v4): v3 B4 Ask/Build pass was 0.5 because training
# had only 58 ask + 3 build rows in an 8,000 sample. Curated synthetic
# records below (Kodra-original, no eval prompts copied) lift Ask/Build to
# thousands so balanced sampling can teach them without starving Fix.
_ASK_CONCEPTS = [
 ("REST API","A REST API lets apps talk over HTTP: the client sends a request (GET/POST/PUT/DELETE) to a URL and the server returns a response, usually JSON, with a status code.","GET /products returns a JSON list; POST /orders creates an order."),
 ("HTTP status codes","Status codes summarise a response: 200 OK, 201 created, 400 bad request, 401 unauthenticated, 403 forbidden, 404 not found, 500 server error. Read the code before the body.","A 404 on /users/9 means that user does not exist."),
 ("JSON","JSON is a text data format of objects, arrays, strings, numbers, booleans and null. Keys are quoted strings; parse it before use and validate required fields.","{\"name\": \"Aline\", \"age\": 21}"),
 ("variables and types","A variable names a value; its type (string, number, boolean, list, dict) decides which operations are valid. Convert explicitly instead of mixing types.","int('42') + 1 == 43, but '42' + 1 raises TypeError."),
 ("functions","A function packages steps behind a name with parameters and a return value. Keep it small, one job, and test it with normal and edge inputs.","def add(a, b): return a + b"),
 ("loops","A loop repeats work: for iterates items, while repeats until a condition fails. Guard while loops so the condition eventually becomes false.","for item in cart: total += item.price"),
 ("conditionals","if/elif/else choose a branch by a boolean condition. Order specific cases first and always handle the fallback case.","if age >= 18: adult else: minor."),
 ("lists and dictionaries","A list is ordered items by index; a dictionary maps keys to values for fast lookup by name. Choose list for sequences, dict for records.","user = {'name': 'Aline'}; user['name']"),
 ("IndexError","IndexError means an index is outside the list length: valid indexes run 0 to len(items)-1. Check the length before indexing or iterate directly.","items=[1,2,3]; items[3] fails because length is 3."),
 ("KeyError","KeyError means a dictionary has no such key. Use .get(key, default) for optional values and check spelling/casing of required keys.","data.get('email', '') avoids crashing."),
 ("TypeError","TypeError means an operation got the wrong type, like adding a string to a number. Print type(x), convert at the boundary, then retry.","float(price_text) before arithmetic."),
 ("None and null checks","None means no value. Check `if x is None` before calling methods on x, and give defaults where a missing value is normal.","name = user.get('name') or 'Guest'"),
 ("exceptions and try/except","try runs risky code; except handles a specific failure with a useful message or fallback. Never swallow every exception silently.","try: parse() except ValueError: show 'invalid number'"),
 ("debugging method","Debug in order: reproduce, read the exact error and line, print the values involved, form one hypothesis, change one thing, retest. Do not guess-edit many files.","A failing test plus one print beats ten random edits."),
 ("unit tests","A unit test checks one behaviour with arrange/act/assert. Cover the happy path, boundaries, and the bug you just fixed so it cannot return.","assert add(2, 3) == 5"),
 ("Git basics","Git tracks versions: status shows changes, add stages, commit saves a snapshot with a message, push shares it, pull updates. Branch for risky work.","git checkout -b fix/login"),
 ("pull requests","A pull request proposes a branch for review: describe what changed, why, and how it was tested. Merge only after review and passing checks.","Small PRs review faster than giant ones."),
 ("authentication","Authentication proves who a user is (login); authorization decides what they may do (roles/permissions). Hash passwords, never store them plain.","Admin role can delete; customer role cannot."),
 ("password hashing","Store a salted hash (bcrypt/argon2), never the password itself. On login, hash the attempt and compare; a database leak then exposes no passwords.","bcrypt.hashpw(password, bcrypt.gensalt())"),
 ("sessions and tokens","After login the server issues a session cookie or token; each request presents it and the server verifies identity and expiry. Revoke on logout.","An expired token returns 401."),
 ("SQL basics","SQL queries tables: SELECT reads, INSERT adds, UPDATE changes, DELETE removes, WHERE filters, JOIN combines related tables by keys.","SELECT name FROM students WHERE class_id = 3;"),
 ("database design","Model entities as tables with primary keys, link them with foreign keys, avoid repeating data, and index columns you filter or join on often.","orders.user_id references users.id"),
 ("Postgres vs SQLite","SQLite is a single file, great for small/local apps; Postgres is a server database for many users, concurrency and production hosting.","Prototype on SQLite, ship multi-user on Postgres."),
 ("frontend vs backend","Frontend runs in the browser (HTML/CSS/JS, what users see); backend runs on a server (API, database, secrets, business rules). Never put secrets in frontend code.","The API key stays on the backend."),
 ("HTML structure","HTML gives meaning: header, nav, main, section, footer, headings in order, alt text on images, labels on inputs. Structure first, styling second.","<main><h1>Shop</h1>...</main>"),
 ("CSS layout","CSS controls layout: flexbox for rows/columns, grid for two-dimensional layouts, media queries for phone widths. Avoid fixed pixel widths that overflow.","display:flex; gap:1rem; flex-wrap:wrap"),
 ("responsive design","Responsive pages adapt to screen width: fluid widths, max-width containers, stacking columns on phones, tap targets at least 44px, no horizontal scroll.","@media (max-width:640px){.grid{grid-template-columns:1fr}}"),
 ("JavaScript DOM","The DOM is the page as objects; querySelector finds elements, addEventListener reacts to clicks/input, textContent sets safe text. Escape user data before innerHTML.","button.addEventListener('click', save)"),
 ("fetch and async","fetch returns a promise; await it inside async functions, check response.ok, parse JSON, and handle network failure with a friendly message and retry.","const r = await fetch('/api/items'); if(!r.ok) throw ..."),
 ("CORS","CORS is the browser blocking cross-origin calls unless the server allows that origin. Fix it on the server with an explicit allowlist, not by disabling security.","Access-Control-Allow-Origin: https://your-app.example"),
 ("environment variables","Secrets and config live in environment variables on the host, never in code or Git. Read them at startup and fail clearly if a required one is missing.","DATABASE_URL is set in the host dashboard."),
 ("API keys","An API key identifies a caller for quota and billing. Show it once, store only its hash, allow revoke/rotate, and never log the full key.","A leaked key is revoked and replaced."),
 ("rate limiting","Rate limiting caps requests per user/IP per window, returning 429 when exceeded. It protects quota, cost and abuse on public endpoints.","Free plan: 5 requests per minute."),
 ("caching","Caching stores a result to reuse: faster and cheaper, but stale. Set a TTL and invalidate when the underlying data changes.","Cache the product list for 60 seconds."),
 ("pagination","Pagination returns large lists in pages with limit/offset or cursors, plus a total or next link. Never return an unbounded table to the browser.","GET /items?limit=20&offset=40"),
 ("validation","Validate input on the server: required fields, types, lengths, ranges, formats. Client checks help users; server checks keep data safe.","Reject a negative price with 400."),
 ("XSS prevention","XSS injects script through unescaped user data. Render user text with textContent or escape HTML, and use a content security policy.","Never innerHTML a comment without escaping."),
 ("SQL injection prevention","Use parameterised queries so user input can never become SQL code. String-built queries are an open door to the database.","cursor.execute('SELECT * FROM u WHERE id=%s', (uid,))"),
 ("file uploads","Validate upload type by content, cap size, rename files, store outside the web root or in object storage, and never execute uploads.","Accept JPG/PNG/WebP up to 10 MB only."),
 ("deployment","Deploy means publishing code to a host with env vars, a start command, health checks and logs. Verify the live build changed before telling users to test.","Merged is not deployed; check the version endpoint."),
 ("Docker basics","A Dockerfile describes an image: base, copy code, install deps, start command. Containers make local and production run the same way.","docker build -t app . && docker run -p 8080:8080 app"),
 ("logging","Log events with time, level and context, but never secrets or full tokens. Errors need the cause; users get a friendly message.","logger.error('payment failed', {orderId})"),
 ("architecture layers","Separate UI, API, business logic and data access so each can change and test alone. Thin controllers, services for rules, repositories for queries.","Route -> service -> database, not route -> SQL everywhere."),
 ("monolith vs microservices","A monolith is one deployable app: simpler to build and run. Microservices split by domain for scale/teams but add network and ops cost. Start monolith.","Split only when a part truly needs independent scale."),
 ("queues and background jobs","Slow work (email, reports, generation) goes to a background job so requests stay fast. Jobs need retries, idempotency and a visible status.","Send the receipt email from a worker."),
 ("idempotency","Idempotent operations can repeat safely: a client_request_id lets the server return the first result instead of charging or creating twice.","Double-tap Buy creates one order."),
 ("credits and quotas","Credits meter expensive actions per plan with a hard cap and refund on failure. Show the cost before the action and never double-charge retries.","Build costs 5 credits, refunded if it fails."),
 ("webhooks","A webhook is a server-to-server POST when an event happens (payment, delivery). Verify its signature, respond fast, and make handling idempotent.","Verify the payment webhook before granting a plan."),
 ("payments flow","Checkout collects payment with the provider; only a verified webhook or server check grants the plan. Never trust a browser success page alone.","Sandbox first, live keys separate."),
 ("email verification","Send a single-use expiring token link, store only its hash, mark verified on click. Needs a verified sending domain to reach all users.","Reset links expire and work once."),
 ("search and filters","Search matches text; filters narrow by category/price/status. Combine them, keep state in the URL, and show an empty state with a clear-filters action.","No results: suggest removing a filter."),
 ("cart logic","A cart holds items with quantities; totals recompute from price x quantity plus delivery/tax rules. Validate stock and prices again at checkout on the server.","Never trust a total sent by the browser."),
 ("forms UX","Label every input, validate inline with specific messages, keep entered values on error, disable submit while sending, and confirm success clearly.","'Email is invalid' beats 'Error'."),
 ("accessibility","Accessibility: semantic HTML, labels, focus visible, contrast, keyboard reachability, alt text. It helps every user, including on phones in sunlight.","Buttons are <button>, not clickable divs."),
 ("performance basics","Ship less: compress images, lazy-load below the fold, cache static assets, avoid huge JS bundles, and measure before optimising.","A 4 MB hero image slows every phone."),
 ("Kinyarwanda tech terms","Mu Kinyarwanda: database ni ububiko bw'amakuru, server ni mudasobwa itanga serivisi, API ni uburyo porogaramu zivugana, bug ni ikosa muri code, deploy ni ugushyira porogaramu kuri internet.","API: porogaramu isaba (request), indi igasubiza (response)."),
 ("learning to code","Learn by building small complete things: one concept, one tiny project, one test. Read errors fully; they name the file, line and cause.","Finish a to-do app before starting five tutorials."),
 ("code review","Review for correctness, security, tests and clarity, in that order. Comment on the code, suggest the fix, and approve only what you understand.","Ask: what breaks if this input is empty?"),
 ("refactoring safely","Refactor with tests green before and after, in small steps, without changing behaviour. Rename and extract before rewriting.","No tests? Add a characterisation test first."),
 ("data modelling for shops","A shop needs products, categories, orders, order_items, customers and payments. Order items snapshot the price at purchase time.","Price changes must not rewrite old orders."),
 ("auth policy for websites","Add login only when the app type needs accounts (dashboard, management, saved private data) or the user asked. Public sites and guest shopping need no login wall.","A portfolio with a login wall loses visitors."),
 ("empty states","Every list needs an empty state: explain what belongs here and give the first action. A blank page looks broken, not empty.","No projects yet -> Create your first app."),
 ("error messages for users","User errors say what happened and what to do next, in plain words, without provider names, stack traces or blame. Keep details in server logs.","'Kodra is busy, credits not charged. Retry.'"),
]
def _ask_records():
    records = []
    def add(user, assistant, source):
        r = _record("ask", user, assistant, source)
        if r: records.append(r)
    for topic, explain, example in _ASK_CONCEPTS:
        add(f"Explain {topic} in simple words, with an example.",
            f"{explain} Example: {example}", f"synthetic:ask_concepts:{topic}")
        add(f"What is {topic}? Teach me like a beginner.",
            f"{topic}: {explain} Example: {example}", f"synthetic:ask_concepts:{topic}")
        add(f"How do I use {topic} correctly in a real app?",
            f"{explain} In practice: {example} Test the edge cases and handle failure with a clear message.",
            f"synthetic:ask_concepts:{topic}")
        add(f"Sobanura {topic} mu Kinyarwanda, utange urugero.",
            f"{topic}: {explain} Urugero: {example}", f"synthetic:ask_concepts_rw:{topic}")
        add(f"I am stuck on {topic}. What should I check first?",
            f"Start here: {explain} Then verify with this case: {example} Change one thing at a time and retest.",
            f"synthetic:ask_concepts:{topic}")
        add(f"What mistakes do beginners make with {topic}?",
            f"Common mistake: skipping the basics. {explain} Correct case: {example}",
            f"synthetic:ask_concepts:{topic}")
        add(f"Explain {topic} to a shop owner building their first website.",
            f"In plain words: {explain} Example: {example}",
            f"synthetic:ask_concepts:{topic}")
        add(f"How does {topic} affect security and reliability?",
            f"{explain} Get it wrong and users see errors or data leaks; get it right: {example}",
            f"synthetic:ask_concepts:{topic}")
        add(f"Quiz me on {topic}: question and answer.",
            f"Question: what is {topic} and when do you use it? Answer: {explain} Example: {example}",
            f"synthetic:ask_concepts:{topic}")
        add(f"Give me a short lesson on {topic} with a practice task.",
            f"Lesson: {explain} Example: {example} Practice: rebuild that example yourself, then break it on purpose and fix it.",
            f"synthetic:ask_concepts:{topic}")
    # Error-debug scenarios: error x context combinations.
    errors = [
      ("IndexError: list index out of range","the index is beyond the list length; check len(items) before indexing or iterate the list directly"),
      ("KeyError: 'email'","the dictionary has no 'email' key; use .get('email', '') for optional fields and validate required input"),
      ("TypeError: unsupported operand type(s) for +: 'int' and 'str'","a number and text were added; convert with int()/float() at the input boundary"),
      ("ModuleNotFoundError","the package is not installed in this environment; install it into the same environment that runs the code and pin the version"),
      ("404 Not Found from my API","the route or id does not exist; check the URL, method, and that the record id is real"),
      ("401 Unauthorized","no valid login/token was sent or it expired; log in again and send the credential the API expects"),
      ("CORS error in the browser","the server did not allow this origin; add the exact frontend origin to the server allowlist"),
      ("blank page after deploy","a JS error or empty data stopped rendering; open console/logs, render sample content statically, fix the first error"),
    ]
    contexts = ["in my Python script","in my web app","after deploying","on my phone browser",
                "in my shop project","in my school app","while testing","in production"]
    for err, fix in errors:
        for ctx in contexts:
            add(f"I get '{err}' {ctx}. What causes it and how do I fix it?",
                f"Cause and fix: {fix}. Reproduce it, read the exact line, change one thing, then retest the same case.",
                f"synthetic:ask_debug:{err[:24]}")
            add(f"Sobanura ikosa '{err}' {ctx} n'uko naryikosora.",
                f"Impamvu n'igisubizo: {fix}. Ongera ugerageze, usome umurongo w'ikosa, uhindure ikintu kimwe, wongere ugerageze.",
                f"synthetic:ask_debug_rw:{err[:24]}")
    return records

# (name, pages, features, auth: none|guest|inherent, entity)
_BUILD_TYPES = [
 ("e-commerce shop",["home","shop","product","cart","checkout","orders"],["search","category filters","cart drawer","checkout form"],"guest","products"),
 ("school management system",["dashboard","students","classes","fees","reports"],["student records","fee tracking","class lists"],"inherent","students"),
 ("hospital management app",["dashboard","patients","appointments","doctors"],["patient records","appointment booking","doctor schedules"],"inherent","patients"),
 ("church website",["home","sermons","events","giving","contact"],["sermon list","event calendar","giving form"],"none","sermons"),
 ("restaurant website",["home","menu","reservations","contact"],["menu with photos","table reservation","opening hours"],"guest","menu items"),
 ("football news blog",["home","articles","teams","article detail"],["latest news","team filters","search"],"none","articles"),
 ("portfolio website",["home","projects","about","contact"],["project gallery","skills","contact form"],"none","projects"),
 ("digital services marketplace",["home","services","service detail","cart","checkout","orders"],["service catalogue","custom request","cart","checkout"],"guest","services"),
 ("movie streaming site",["home","movies","movie detail","my list"],["search","genre filters","watch player","my list"],"guest","movies"),
 ("hotel booking site",["home","rooms","room detail","booking"],["room search","date picker","booking form"],"guest","rooms"),
 ("CRM dashboard",["dashboard","customers","deals","tasks"],["customer pipeline","deal stages","reminders"],"inherent","customers"),
 ("inventory system",["dashboard","products","stock","suppliers"],["stock levels","low-stock alerts","supplier list"],"inherent","stock items"),
 ("personal finance app",["dashboard","transactions","budgets","reports"],["income/expense tracking","monthly budget","charts"],"inherent","transactions"),
 ("real estate listings",["home","listings","property detail","agents"],["search by area","price filters","agent contact"],"none","properties"),
 ("gym website",["home","classes","trainers","membership"],["class schedule","trainer profiles","join form"],"guest","classes"),
 ("salon booking app",["home","services","stylists","booking"],["service list","stylist choice","time slots"],"guest","appointments"),
 ("pharmacy store",["home","medicines","cart","checkout"],["search medicines","cart","delivery form"],"guest","medicines"),
 ("library system",["dashboard","books","members","loans"],["book catalogue","borrow/return","due dates"],"inherent","books"),
 ("bus ticket booking",["home","routes","seats","ticket"],["route search","seat picker","ticket summary"],"guest","routes"),
 ("farm produce marketplace",["home","produce","farmer detail","cart"],["produce listings","farmer profiles","cart"],"guest","produce"),
 ("music streaming app",["home","songs","playlists","player"],["search","playlists","audio player"],"guest","songs"),
 ("job board",["home","jobs","job detail","apply"],["job search","category filters","apply form"],"guest","jobs"),
 ("event ticketing site",["home","events","event detail","tickets"],["event list","ticket types","checkout"],"guest","events"),
 ("recipe website",["home","recipes","recipe detail","categories"],["search","ingredients","step-by-step cooking"],"none","recipes"),
 ("travel guide site",["home","destinations","destination detail","tours"],["destination cards","tour list","booking enquiry"],"none","destinations"),
 ("clinic appointment app",["home","doctors","booking","my visits"],["doctor list","time slots","visit history"],"inherent","appointments"),
 ("warehouse dashboard",["dashboard","inventory","shipments","reports"],["stock in/out","shipment tracking","reports"],"inherent","shipments"),
 ("school website",["home","about","classes","news","contact"],["class info","news","admission form"],"none","news posts"),
 ("law firm website",["home","practice areas","lawyers","contact"],["practice areas","lawyer profiles","consultation form"],"none","lawyers"),
 ("construction company site",["home","projects","services","quote"],["project gallery","services","quote request"],"none","projects"),
 ("fashion store",["home","shop","product","cart","checkout"],["size filters","cart","checkout"],"guest","products"),
 ("electronics store",["home","shop","deals","cart","checkout"],["category filters","deals","cart","checkout"],"guest","products"),
 ("car rental site",["home","cars","car detail","booking"],["car search","date range","booking form"],"guest","cars"),
 ("cleaning service site",["home","services","pricing","book"],["service packages","pricing","booking form"],"guest","services"),
 ("online course platform",["home","courses","course detail","lessons"],["course catalogue","lessons","progress"],"inherent","courses"),
 ("charity donation site",["home","causes","donate","stories"],["cause cards","donation form","impact stories"],"guest","causes"),
 ("pet shop",["home","shop","product","cart","checkout"],["pet categories","cart","checkout"],"guest","products"),
 ("bakery website",["home","menu","order","contact"],["menu with photos","pre-order form","location"],"guest","baked goods"),
 ("admin analytics dashboard",["dashboard","users","revenue","settings"],["KPI cards","charts","user table"],"inherent","metrics"),
 ("chat support console",["inbox","conversation","customers","settings"],["conversation list","reply box","customer info"],"inherent","conversations"),
]
def _auth_sentence(auth, explicit=None):
    if explicit == "no":
        return "Auth: not included, as requested; every page is public."
    if explicit == "yes":
        return "Auth: included as requested (sign up, log in, log out) with per-user data."
    return {"none": "Auth: not included; this is a public site, a login wall would only block visitors.",
            "guest": "Auth: guest-first; visitors browse and buy/book as guests, account optional for saved data.",
            "inherent": "Auth: included because this app type holds private records (sign up, log in, log out, roles)."}[auth]

def _build_records():
    records = []
    def add(user, assistant, source):
        r = _record("build", user, assistant, source)
        if r: records.append(r)
    styles = ["modern clean design, perfect on mobile with no overlapping text",
              "dark elegant design, mobile-first",
              "bright friendly design, fast on phones",
              "professional minimal design with strong typography"]
    for name, pages, features, auth, entity in _BUILD_TYPES:
        page_list = ", ".join(pages); feat_list = ", ".join(features)
        for style in styles:
            add(f"Build a complete {name} with {feat_list}, {style}.",
                f"Plan for the {name}: pages {page_list}. Features: {feat_list}, with real sample {entity} (12+ cards with photos where relevant), search/filter where listed, and working buttons (no dead controls). {_auth_sentence(auth)} Layout is responsive with no overlapping text on phones; footer included. Data model: {entity} plus the records each feature needs, validated on the server.",
                f"synthetic:build_plan:{name}")
        add(f"Nubakira {name} yuzuye ifite {feat_list}, ikore neza kuri telefoni.",
            f"Gahunda ya {name}: pages {page_list}. Features: {feat_list}, hamwe na {entity} z'urugero nyazo, buttons zikora zose. {_auth_sentence(auth)} Design ikora kuri telefoni nta magambo ahuriraho.",
            f"synthetic:build_plan_rw:{name}")
        add(f"Build a {name}. No login please, keep it public.",
            f"Plan: pages {page_list}; features {feat_list}; sample {entity} included. {_auth_sentence(auth, 'no')} Responsive, working controls, footer.",
            f"synthetic:build_auth:{name}")
        add(f"Build a {name} with sign up, log in and log out that really work.",
            f"Plan: pages {page_list}; features {feat_list}; sample {entity} included. {_auth_sentence(auth, 'yes')} Passwords hashed, sessions expire, private data is per-user.",
            f"synthetic:build_auth:{name}")
        # Compact HTML example: structure the model should emit, not a plan.
        cards = "".join(
            f'<article class="card"><h3>{entity.title()} {i}</h3><p>Sample {entity} with a short description.</p>'
            f'<button type="button">View</button></article>' for i in range(1, 5))
        nav = "".join(f'<a href="#{p.replace(" ", "-")}">{p.title()}</a>' for p in pages[:4])
        html = ("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
                "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
                f"<title>{name.title()}</title><style>body{{font-family:system-ui;margin:0}}"
                "header,footer{padding:1rem;background:#111;color:#fff}nav a{color:#fff;margin-right:1rem}"
                ".grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:1rem;padding:1rem}"
                ".card{border:1px solid #ddd;border-radius:12px;padding:1rem}</style></head><body>"
                f"<header><strong>{name.title()}</strong><nav>{nav}</nav></header>"
                f"<main><section id=\"home\"><h1>{name.title()}</h1><p>{feat_list}.</p></section>"
                f"<section class=\"grid\">{cards}</section></main>"
                "<footer>Built with Kodra</footer></body></html>")
        add(f"Build a {name} as one complete HTML file with {feat_list}.",
            f"Here is a complete single-file {name} (pages: {page_list}). {_auth_sentence(auth)}\n```html\n{html}\n```",
            f"synthetic:build_html:{name}")
        for feat in features:
            add(f"In my {name}, how should {feat} work?",
                f"{feat.title()} in the {name}: it works on the {entity} data, updates the page without a reload where possible, validates input, and shows a clear empty/error state. Pages involved: {page_list}. {_auth_sentence(auth)}",
                f"synthetic:build_feature:{name}")
        for style in styles:
            add(f"Build a {name} for a Rwandan business, {style}, prices in RWF where relevant.",
                f"Plan for the {name}: pages {page_list}. Features: {feat_list}, sample {entity} with Rwandan names/prices in RWF, phone-friendly layout, working controls. {_auth_sentence(auth)}",
                f"synthetic:build_plan_rw_business:{name}")
        add(f"What pages and data does a {name} need?",
            f"Pages: {page_list}. Core data: {entity} and the records behind {feat_list}. {_auth_sentence(auth)} Start with the smallest complete version, then add modules.",
            f"synthetic:build_plan:{name}")
    return records


def build_records(repo_root: str | Path, tool_count: int = 5000, seed: int = 42) -> list[dict]:
    root = Path(repo_root); records = []
    for path in sorted((root / "knowledge").glob("*.json")):
        for e in json.loads(path.read_text()):
            title, content = e.get('title',''), str(e.get("content", ""))
            src = f"knowledge/{path.name}:{e.get('id','')}"
            for q in (f"Explain and apply: {title} ({', '.join(e.get('tags',[]))})",
                      f"How do I handle: {title}?",
                      f"I hit this problem: {title}. What is the cause and the fix?",
                      f"Sobanura: {title}, n'uko nabikemura."):
                r = _record("ask", q, content, src)
                if r: records.append(r)
    records.extend(_ask_records())
    records.extend(_build_records())
    for manifest in sorted((root / "templates").glob("*/manifest.json")):
        m = json.loads(manifest.read_text())
        for q in (f"Build a {m.get('name','')} ({m.get('category','')}). Pages: {', '.join(m.get('pages',[]))}. Stack: {', '.join(m.get('stack',[]))}.",
                      f"Plan a {m.get('name','')} app: which pages, modules and database?",
                      f"Nubakira {m.get('name','')} yuzuye, ikore kuri telefoni."):
                r = _record("build", q,
                        f"Blueprint: pages {m.get('pages',[])}; modules {m.get('modules',[])}; database {m.get('database','none')}; test: {m.get('test_command','')}; deploy: {m.get('deploy','')}.",
                        f"templates/{manifest.parent.name}/manifest.json")
                if r: records.append(r)
    if tool_count > 0:
        import sys; sys.path.insert(0, str(root / "kodra-core"))
        from datasets.tool_dataset import generate_examples, TAUGHT_TOOLS
        for ex in generate_examples(count=tool_count, seed=seed):
            records.extend(_tool_records(ex, TAUGHT_TOOLS))
        records.extend(_direct_first_step_records())
    seen, out = set(), []
    for r in records:
        if r["id"] not in seen:
            seen.add(r["id"]); out.append(r)
    return out

def write_dataset(repo_root, output_dir, tool_count=5000, seed=42) -> dict:
    records = build_records(repo_root, tool_count, seed)
    out = Path(output_dir); out.mkdir(parents=True, exist_ok=True)
    counts = {}
    for split in ("train", "val", "test"):
        rows = [r for r in records if r["split"] == split]
        counts[split] = len(rows)
        (out / f"{split}.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + ("\n" if rows else ""))
    manifest = {"total": len(records), "splits": counts,
                "task_types": {t: sum(1 for r in records if r["task_type"] == t) for t in sorted({r["task_type"] for r in records})},
                "sources": "Kodra curated knowledge + template manifests + synthetic tool trajectories only; no customer code/secrets",
                "tool_count_requested": tool_count, "seed": seed}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest
