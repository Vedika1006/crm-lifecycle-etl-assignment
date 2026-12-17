# Part A: Lifecycle Design

## 1. Lifecycle stages and entry conditions

I designed the lifecycle using the information available in the five CRM datasets. A lead is considered a customer if they have at least one valid order. All date-based calculations use the `--as-of` date (2026-11-16 for this run).

| Order | Stage | Entry condition | Owner team | Priority |
|---|---|---|---|---|
| 1 | Customer at risk | Customer with an Escalated ticket or an Open/Pending ticket of High severity | Service | P1 |
| 2 | Renewal window | Latest contract expires in 1–90 days | Renewals | P1 within 30 days, otherwise P2 |
| 3 | Lapsed customer | Latest contract expires today or has already expired | Win-back | P2 |
| 4 | Onboarding | First order placed within the last 30 days | Customer Success (Onboarding) | P2 |
| 5 | Active customer | Any remaining customer | Account Management | P3 |
| 6 | Opportunity | Non-customer with an open opportunity in Qualification, Proposal or Negotiation | Enterprise/Inside Sales | P1 |
| 7 | Disqualified | Non-customer marked Disqualified | Marketing Nurture | P3 |
| 8 | Lost | Non-customer marked Lost or having only Closed Lost opportunities | Win-back | P3 |
| 9 | SQL | Lead score ≥ 60 | Enterprise/Inside Sales | P1 if score ≥ 80, otherwise P2 |
| 10 | MQL | Lead score ≥ 30 | Marketing Nurture | P2 |
| 11 | Dormant | Previously engaged lead with no activity for more than 90 days | Reactivation | P3 |
| 12 | Subscriber | Any remaining lead | Marketing Nurture | P3 |

Enterprise Sales handles companies with at least 200 employees. Smaller companies and those with unknown company sizes are assigned to Inside Sales.

## 2. Lead scoring

I assigned different weights to activities based on how strongly they indicate purchase intent.

| Activity | Points |
|---|---|
| Web visit | 1 |
| Email open | 1 |
| Form submission | 5 |
| Call | 8 |
| Meeting | 15 |
| Demo request | 25 |

To account for recency, activities within the last 30 days receive full points, activities from 31–90 days ago receive half the points, and older activities receive one-quarter of the points. The final score is capped at 100.

I chose this approach because a recent demo request or meeting is a stronger buying signal than an old website visit or email open.

## 3. Team ownership

- **Service:** Resolves serious customer complaints before further sales or renewal conversations.
- **Renewals:** Protects existing revenue by contacting customers before their contracts expire.
- **Win-back:** Attempts to recover lost leads and customers whose contracts have expired.
- **Customer Success:** Helps new customers during their initial experience.
- **Account Management:** Maintains relationships with existing customers.
- **Enterprise and Inside Sales:** Handle active opportunities and sales-qualified leads based on company size.
- **Marketing Nurture:** Develops leads that are not currently ready for sales.
- **Reactivation:** Re-engages leads who were previously active but have gone quiet.

## 4. Precedence and overlapping stages

The pipeline checks the lifecycle stages in the order listed above. The first matching condition wins, ensuring that every lead receives exactly one stage, team and priority.

I based this order on the following considerations:

- Retaining existing customers is prioritized over acquiring new ones.
- Serious customer complaints take precedence over renewals.
- An open sales opportunity is a stronger buying signal than an activity-based score or potentially outdated lead status.
- Lost and Disqualified statuses take precedence over score-based qualification.
- A lead can still qualify as MQL or SQL based on its recency-weighted score before being considered Dormant.

In the current dataset, 12 customers qualify for the renewal window, but 3 also have risky support tickets. Therefore, 3 are routed to Service and the remaining 9 to Renewals. This demonstrates why precedence is necessary.

## 5. Business assumptions and clarification questions

| Assumption | Question I would ask the business |
|---|---|
| A valid order is more reliable than lead status for identifying customers. | Should an order always determine customer status? |
| Leads with no activity should be Subscribers rather than Dormant. All 28 leads with zero activities are classified as Subscribers in this dataset. | Should never-engaged leads be treated differently from previously engaged leads? |
| The renewal window is 90 days and onboarding lasts 30 days. | What renewal notice period and onboarding duration does Furnishka actually follow? |
| Escalated tickets and unresolved high-severity tickets indicate customer risk. | Should medium-severity tickets also qualify as customer risk? |
| Companies with at least 200 employees require Enterprise Sales. | Is company size the correct basis for assigning sales teams? |
| Scores of 30 and 60 identify MQLs and SQLs respectively. | Is historical conversion data available to validate these thresholds? |
| An open opportunity takes precedence over a Lost or Disqualified status. | Should an active opportunity override a previously recorded disqualification? |
