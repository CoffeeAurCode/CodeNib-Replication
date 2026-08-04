from brew_kit import Order

LEADPIPE = r"C:\Users\BIT\Coding\CodeNib-Learning\Leadpipe_CRM"
SALESRABBIT = r"C:\Users\BIT\Coding\CodeNib-Learning\SalesRabbit_automation"

ORDER_BOOK = [
    Order(
        order_id="lp-phone",
        repo_path=LEADPIPE,
        question=(
            "A user types a phone number as '(514) 555-0142' and it is stored as "
            "'+15145550142'. Where in the backend is that conversion to E.164 done, "
            "and what happens to a number that cannot be converted?"
        ),
        expected_files=["backend/app/core/phone.py"],
    ),
    Order(
        order_id="lp-city",
        repo_path=LEADPIPE,
        question=(
            "Users frequently misspell or abbreviate city names when entering an "
            "address. Where does the backend match a typed city against the list of "
            "known cities when the spelling is not exact?"
        ),
        expected_files=["backend/app/services/city_matching.py"],
    ),
    Order(
        order_id="lp-dberror",
        repo_path=LEADPIPE,
        question=(
            "When a database constraint is violated the API returns a readable "
            "sentence rather than a raw Postgres error string. Where is that "
            "translation implemented?"
        ),
        expected_files=["backend/app/core/db_errors.py"],
    ),
    Order(
        order_id="lp-sms",
        repo_path=LEADPIPE,
        question=(
            "Where is an outbound text message actually handed to the third party "
            "messaging provider, and what happens when the provider credentials are "
            "not configured?"
        ),
        expected_files=["backend/app/integrations/twilio_client.py"],
    ),
    Order(
        order_id="lp-decision",
        repo_path=LEADPIPE,
        question=(
            "During an automated complaint intake conversation, something decides "
            "whether to ask the caller one more question or to emit the finished "
            "complaint record. Where is that branching decision made?"
        ),
        expected_files=["backend/app/ai/decision_engine.py"],
    ),
    Order(
        order_id="sr-hmac",
        repo_path=SALESRABBIT,
        question=(
            "An inbound webhook request arrives with a signature header. Where is "
            "that signature checked against the request body, and is the comparison "
            "resistant to timing attacks?"
        ),
        expected_files=["src/utils/hmac.ts"],
    ),
    Order(
        order_id="sr-loop",
        repo_path=SALESRABBIT,
        question=(
            "Two external systems are synchronised in both directions. What stops a "
            "record created by the first system from bouncing back through the second "
            "system and being created again?"
        ),
        expected_files=["src/utils/loopPrevention.ts"],
    ),
    Order(
        order_id="sr-slot",
        repo_path=SALESRABBIT,
        question=(
            "A job duration in hours is turned into a booking length that is always "
            "an even number of hours and never exceeds a maximum. Where is that "
            "rounding rule implemented?"
        ),
        expected_files=["src/utils/slotCalculator.ts"],
    ),
]
