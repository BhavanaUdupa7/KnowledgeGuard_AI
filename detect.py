"""Detection logic aligned with KnowledgeGuard notebooks 01-07."""
import hashlib
import re
from datetime import datetime
import pandas as pd

SETTINGS = {"similarity_threshold": 0.80, "logic_version": "notebook-6-app-baseline-safe"}

# These are document metadata, not policy statements or measurements.
_METADATA_LINE = re.compile(
    r"(?im)^[ \t]*(?:"
    r"effective\s+date|published(?:\s+date|\s+on)?|"
    r"last\s+updated|updated\s+on|revision\s+date|"
    r"document\s+version|version"
    r")[ \t]*(?::|[-–]|(?=\d)|$).*$"
)

_CALENDAR_DATE = re.compile(
    r"(?i)\b(?:"
    r"\d{1,2}\s+(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|"
    r"may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|"
    r"nov(?:ember)?|dec(?:ember)?)\s+\d{4}"
    r"|(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|"
    r"dec(?:ember)?)\s+\d{1,2},?\s+\d{4}"
    r"|\d{1,2}[/-]\d{1,2}[/-]\d{4}"
    r")\b"
)


def dates(text):
    """Extract document chronology separately from policy statement content."""
    when = extract_document_date(text)
    m = re.search(
        r"(?:last updated|updated on|revision date)\s*[:\-]?\s*"
        r"(\d{1,2}\s+[A-Za-z]+\s+\d{4})",
        text,
        re.I,
    )
    return {
        "effective": None if pd.isna(when) else when.strftime("%Y-%m-%d"),
        "revision": m[1] if m else None,
    }


def strip_document_metadata(text):
    """Remove standalone document metadata lines without changing policy text."""
    return _METADATA_LINE.sub("", str(text))


def sentences(text):
    cleaned = clean_text(strip_document_metadata(text))
    return extract_headings_and_sentences(cleaned)[1]


def _ordered_measurements(sentence):
    measurements = extract_measurements(sentence)
    grouped = {}
    for item in measurements:
        grouped.setdefault(item["key"], []).append(item)
    return grouped


def run(docs, encode, predict, target_version_ids=None):
    """
    Apply Notebook 04 logic to selected new document versions only.

    Documents must contain version_id, filename, text and effective. If
    target_version_ids is supplied, only pairs involving those versions are
    evaluated; the other documents provide the existing-library comparison set.
    """
    targets = None if target_version_ids is None else {int(v) for v in target_version_ids}
    rows = [
        (d, sentence)
        for d in sorted(docs, key=lambda item: item["filename"])
        for sentence in sentences(d["text"])
    ]
    if not rows:
        return []

    vectors = encode([sentence for _, sentence in rows])
    matrix = vectors @ vectors.T

    pairs = []
    for i, (d1, s1) in enumerate(rows):
        for j in range(i + 1, len(rows)):
            d2, s2 = rows[j]
            if d1["version_id"] == d2["version_id"]:
                continue
            if targets is not None and d1["version_id"] not in targets and d2["version_id"] not in targets:
                continue
            score = round(float(matrix[i][j]), 4)
            if score >= SETTINGS["similarity_threshold"]:
                pairs.append((score, d1, s1, d2, s2))

    findings = []
    for score, d1, s1, d2, s2 in sorted(pairs, key=lambda pair: -pair[0]):
        date1 = pd.to_datetime(d1.get("effective"), errors="coerce")
        date2 = pd.to_datetime(d2.get("effective"), errors="coerce")
        if pd.isna(date1) or pd.isna(date2) or date1 == date2:
            continue

        if date1 < date2:
            older, newer = d1, d2
            first, second = s1, s2
        else:
            older, newer = d2, d1
            first, second = s2, s1

        before = extract_measurements(first)
        after = extract_measurements(second)
        old_by_key = _ordered_measurements(first)
        new_by_key = _ordered_measurements(second)
        common_keys = set(old_by_key).intersection(new_by_key)

        changes = []
        # Match Notebook 04: common measurement keys take the numerical path.
        if common_keys:
            for key in common_keys:
                old_items, new_items = old_by_key[key], new_by_key[key]
                if len(old_items) != len(new_items):
                    continue
                for old_item, new_item in zip(old_items, new_items):
                    old_value, new_value = old_item["value"], new_item["value"]
                    if old_value == new_value:
                        continue
                    if key == "clock_time":
                        change_type = "Time moved earlier" if new_value < old_value else "Time moved later"
                    elif key == "time_range":
                        change_type = "Time range changed"
                    else:
                        change_type = "Increased" if new_value > old_value else "Decreased"
                    changes.append({
                        "finding_category": "Numerical Drift",
                        "change_type": change_type,
                        "review_status": "Pending Human Review",
                        "nli_relationship": "Numerical comparison used",
                        "old_value": old_item["display"],
                        "new_value": new_item["display"],
                    })
        # Match Notebook 04's textual branch: NLI only when neither statement
        # contains a measurement and there is no common measurement key.
        elif not common_keys:
            # If measurements exist but their types do not match, they cannot
            # be compared numerically. Still evaluate the textual relationship.
            label = str(predict(first, second)).lower().strip()
            if label == "contradiction":
                changes.append({
                    "finding_category": "Textual Drift",
                    "change_type": "Textual contradiction detected",
                    "review_status": "High Priority - Human Review",
                    "nli_relationship": label,
                    "old_value": None,
                    "new_value": None,
                })
            elif label == "neutral":
                changes.append({
                    "finding_category": "Textual Drift",
                    "change_type": "Possible textual change",
                    "review_status": "Needs Human Review",
                    "nli_relationship": label,
                    "old_value": None,
                    "new_value": None,
                })
            # Entailment is intentionally not an alert.

        for change in changes:
            alert_row = {
                "finding_id": "",
                "finding_category": change["finding_category"],
                "change_type": change["change_type"],
                "review_status": change["review_status"],
                "source_document": older["filename"],
                "updated_document": newer["filename"],
                "old_statement": first,
                "new_statement": second,
                "old_value": change["old_value"],
                "new_value": change["new_value"],
                "similarity_score": score,
                "nli_relationship": change["nli_relationship"],
            }
            alert = generate_alert(alert_row).to_dict()
            key = "|".join(map(str, [
                older["filename"], newer["filename"], first, second,
                change["old_value"], change["new_value"], change["change_type"],
            ]))
            digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12].upper()
            alert.update(
                alert_id="ALERT-NEW-" + digest,
                finding_id="NEW-" + digest,
                older_version_id=older["version_id"],
                newer_version_id=newer["version_id"],
                system_review_status=change["review_status"],
                chronology="By document date (Notebook 04 logic)",
            )
            findings.append(alert)
    return findings


# ---------- copied from the notebooks ----------
def clean_text(text):

    # Normalize spaces and tabs
    text = re.sub(r'[ \t]+', ' ', text)

    # Preserve paragraph boundaries
    text = re.sub(r'\n\s*\n+', '\n\n', text)

    return text.strip()


def extract_headings_and_sentences(text):

    lines = text.splitlines()

    headings = []
    sentences = []

    current_statement = []

    def save_statement():

        if current_statement:

            statement = " ".join(current_statement).strip()

            if statement:
                parts = re.split(
                    r'(?<=[.!?])\s+(?=[A-Z0-9])',
                    statement
                )

                for part in parts:
                    part = part.strip()

                    if part and part.endswith((".", "!", "?")):
                        sentences.append(part)

            current_statement.clear()

    for line in lines:

        line = line.strip()

        if not line:
            continue

        # Identify numbered section headings
        is_numbered_heading = bool(
            re.match(r'^\d+\.\s+\S', line)
        )

        # Identify standalone title-style headings
        is_title_heading = (
            line.istitle()
            and len(line.split()) <= 8
        )

        # Preserve headings separately
        if is_numbered_heading or is_title_heading:

            save_statement()

            headings.append(line)

        else:

            # Continue collecting wrapped statement lines
            current_statement.append(line)

            # Save when a complete sentence is detected
            if line.endswith((".", "!", "?")):

                save_statement()

    # Save any remaining statement
    save_statement()

    return headings, sentences


def extract_document_date(text):

    text = str(text)

    date_patterns = [
        r'\d{1,2}\s+[A-Za-z]+\s+\d{4}',
        r'\d{1,2}[/-]\d{1,2}[/-]\d{4}',
        r'[A-Za-z]+\s+\d{1,2},?\s+\d{4}'
    ]

    date_formats = [
        "%d %B %Y",
        "%d %b %Y",
        "%d/%m/%Y",
        "%d-%m-%Y",
        "%B %d, %Y",
        "%B %d %Y"
    ]

    # First look for dates with meaningful labels
    labelled_text = re.search(
        r'(?:effective date|last updated|updated on|revision date|published on)'
        r'\s*[:\-]?\s*(.{0,60})',
        text,
        flags=re.IGNORECASE
    )

    search_sections = []

    if labelled_text:
        search_sections.append(labelled_text.group(1))

    search_sections.append(text)

    for section in search_sections:

        for pattern in date_patterns:

            matches = re.findall(pattern, section)

            for date_text in matches:

                for date_format in date_formats:

                    try:
                        return datetime.strptime(
                            date_text,
                            date_format
                        )

                    except ValueError:
                        continue

    return pd.NaT


NUMBER_WORDS = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "fifteen": 15,
    "twenty": 20,
    "twenty-five": 25,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
    "hundred": 100
}


def convert_number(value):

    value = value.lower().strip()

    if value in NUMBER_WORDS:
        return float(NUMBER_WORDS[value])

    try:
        return float(value)

    except ValueError:
        return None


def convert_time_to_minutes(hour, minute, period):

    hour = int(hour)
    minute = int(minute)

    period = period.upper().replace(".", "")

    if period == "AM":

        if hour == 12:
            hour = 0

    elif period == "PM":

        if hour != 12:
            hour += 12

    return hour * 60 + minute


def format_time(minutes):

    hour = int(minutes // 60) % 24
    minute = int(minutes % 60)

    period = "AM" if hour < 12 else "PM"

    display_hour = hour % 12

    if display_hour == 0:
        display_hour = 12

    return f"{display_hour}:{minute:02d} {period}"


def extract_measurements(sentence):

    text = str(sentence).lower()
    # Calendar dates are document metadata, not policy quantities.
    text = _CALENDAR_DATE.sub(" ", text)

    measurements = []

    # -------------------------------------------------
    # 1. Extract time ranges
    # Example: 9 AM to 6 PM
    # -------------------------------------------------

    time_range_pattern = (
        r'(\d{1,2})(?::(\d{2}))?\s*'
        r'(a\.?m\.?|p\.?m\.?)\s*'
        r'(?:to|[-–])\s*'
        r'(\d{1,2})(?::(\d{2}))?\s*'
        r'(a\.?m\.?|p\.?m\.?)'
    )

    time_ranges = list(
        re.finditer(time_range_pattern, text)
    )

    for match in time_ranges:

        start = convert_time_to_minutes(
            match.group(1),
            match.group(2) or "00",
            match.group(3)
        )

        end = convert_time_to_minutes(
            match.group(4),
            match.group(5) or "00",
            match.group(6)
        )

        measurements.append({
            "key": "time_range",
            "value": (start, end),
            "display": (
                f"{format_time(start)} to "
                f"{format_time(end)}"
            )
        })

    # Remove ranges before extracting individual times
    text_without_ranges = re.sub(
        time_range_pattern,
        " ",
        text
    )

    # -------------------------------------------------
    # 2. Extract individual time values
    # Example: before 9:30 AM
    # -------------------------------------------------

    time_pattern = (
        r'(?<!\d)(\d{1,2})'
        r'(?::(\d{2}))?\s*'
        r'(a\.?m\.?|p\.?m\.?)\b'
    )

    for match in re.finditer(
        time_pattern,
        text_without_ranges
    ):

        value = convert_time_to_minutes(
            match.group(1),
            match.group(2) or "00",
            match.group(3)
        )

        measurements.append({
            "key": "clock_time",
            "value": value,
            "display": format_time(value)
        })

    # -------------------------------------------------
    # 3. Extract numerical values and units
    # -------------------------------------------------

    number_pattern = (
        r'\b(?:\d+(?:\.\d+)?|'
        + "|".join(
            re.escape(word)
            for word in sorted(
                NUMBER_WORDS.keys(),
                key=len,
                reverse=True
            )
        )
        + r')\b'
    )

    unit_pattern = (
        r'days?|hours?|minutes?|weeks?|months?|years?|'
        r'percent(?:age)?|employees?|users?|requests?|'
        r'products?|customers?|orders?|files?|'
        r'mb|gb|tb|kb|km|meters?|miles?|'
        r'items?|records?|accounts?|projects?|rupees?|inr'
    )

    quantity_pattern = (
        rf'({number_pattern})\s*({unit_pattern})\b'
    )

    for match in re.finditer(
        quantity_pattern,
        text_without_ranges
    ):

        number_text = match.group(1)
        unit = match.group(2)

        value = convert_number(number_text)

        if value is None:
            continue

        # Normalize unit names
        unit = unit.lower()

        unit_aliases = {
            "day": "days",
            "hour": "hours",
            "minute": "minutes",
            "week": "weeks",
            "month": "months",
            "year": "years",
            "employee": "employees",
            "user": "users",
            "request": "requests",
            "product": "products",
            "customer": "customers",
            "order": "orders",
            "file": "files",
            "item": "items",
            "record": "records",
            "account": "accounts",
            "project": "projects",
            "meter": "meters",
            "rupee": "rupees"
        }

        unit = unit_aliases.get(unit, unit)

        # Determine whether the measurement has a time period
        following_text = text[
            match.end():match.end() + 60
        ]

        period_match = re.match(
            r'\s*(?:per|/|every)\s*'
            r'(day|week|month|year)s?\b',
            following_text
        )

        period = None

        if period_match:

            period = period_match.group(1)

        elif (
            "annual" in following_text
            or "annually" in following_text
            or "every year" in following_text
            or "per annum" in following_text
        ):

            period = "year"

        elif (
            "weekly" in following_text
            or "every week" in following_text
        ):

            period = "week"

        elif (
            "monthly" in following_text
            or "every month" in following_text
        ):

            period = "month"

        # Create normalized measurement key
        if period:

            key = f"{unit}/{period}"

        else:

            key = unit

        measurements.append({
            "key": key,
            "value": value,
            "display": f"{value:g} {key}"
        })

    return measurements


def generate_alert(row):

    finding_id = row["finding_id"]

    category = row["finding_category"]

    change_type = row["change_type"]

    review_status = row["review_status"]


    # Identify the detection method

    if category == "Textual Drift":

        detection_method = "NLI-based contradiction detection"

        alert_title = "Policy Contradiction Detected"

        alert_description = (
            "A contradiction was detected between "
            "statements in two document versions. "
            "Human verification is required."
        )

    else:

        detection_method = "Numerical comparison"

        alert_title = "Numerical Knowledge Change Detected"

        alert_description = (
            f"A numerical change was detected: {change_type}. "
            "The change should be reviewed by an authorised person."
        )


    # Assign priority using the existing review status

    if review_status == "High Priority - Human Review":

        alert_priority = "High"

    else:

        alert_priority = "Normal"


    # Create alert record

    return pd.Series({

        "alert_id": f"ALERT-{finding_id}",

        "finding_id": finding_id,

        "alert_title": alert_title,

        "alert_description": alert_description,

        "detection_method": detection_method,

        "source_document": row["source_document"],

        "updated_document": row["updated_document"],

        "old_statement": row["old_statement"],

        "new_statement": row["new_statement"],

        "old_value": row["old_value"],

        "new_value": row["new_value"],

        "similarity_score": row["similarity_score"],

        "nli_relationship": row["nli_relationship"],

        "change_type": change_type,

        "alert_priority": alert_priority,

        "review_status": review_status

    })