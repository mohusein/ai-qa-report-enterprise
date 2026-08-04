"""Apply the deterministic company category mapping to stored evaluations."""
from db import get_connection, init_db


def update_company_categories() -> list[tuple[str, int]]:
    init_db()
    conn = get_connection()
    try:
        # Correct previously generic Debt classifications when the transcript
        # explicitly identifies Iconic Debt Relief.
        conn.execute(
            """UPDATE CallEvaluations SET detected_loan_type='IDR'
               WHERE lower(COALESCE(transcription_text, ''))
                     LIKE '%iconic debt relief%'"""
        )
        conn.execute(
            """UPDATE CallEvaluations SET category =
               CASE detected_loan_type
                 WHEN 'VA' THEN 'US Home Advisors'
                 WHEN 'Mortgage' THEN 'Magnolia Bank'
                 WHEN 'Magnolia' THEN 'Magnolia Bank'
                 WHEN 'Debt' THEN 'American Resources Center'
                 WHEN 'IDR' THEN 'Iconic Debt Relief'
                 ELSE 'No Evaluation'
               END"""
        )
        conn.commit()
        rows = conn.execute(
            """SELECT category, COUNT(*) AS total
               FROM CallEvaluations GROUP BY category ORDER BY category"""
        ).fetchall()
        return [(row[0], row[1]) for row in rows]
    finally:
        conn.close()


if __name__ == "__main__":
    for category, total in update_company_categories():
        print(f"{category}: {total}")
