# Part A: Lifecycle design

This describes the lifecycle stages, the team that owns each one, how ties are
broken when a lead fits more than one stage, and the business rules I had to
assume. Every entry condition uses **only** data in the five extracts
(`leads`, `activities`, `opportunities`, `orders`, `tickets`). "Today" is the
`--as-of` date passed to the pipeline (2026-11-16 for this run). A **customer**
is any lead with at least one order.

## Stages and entry conditions

| # | Stage | Entry condition (from the extracts) | Owner team | Priority |
|---|---|---|---|---|
| a | **Customer at risk** | Customer with a ticket that is Escalated (any severity), or Open/Pending with High severity | Service | P1 |
| b | **Renewal window** | Customer whose latest `contract_end_date` is 1–90 days after today | Renewals | P1 if ≤30 days, else P2 |
| c | **Lapsed customer** | Customer whose latest `contract_end_date` is today or in the past | Win-back | P2 |
| d | **Onboarding** | Customer whose first `order_date` is within the last 30 days | Customer Success (Onboarding) | P2 |
| e | **Active customer** | Any other customer (contract healthy, past onboarding) | Account Management | P3 |
| f | **Opportunity** | Not a customer, has an open opportunity (Qualification / Proposal / Negotiation) | Enterprise Sales if company_size ≥ 200, else Inside Sales | P1 |
| g | **Disqualified** | Not a customer, lead_status = Disqualified | Marketing Nurture | P3 |
| g | **Lost** | Not a customer, lead_status = Lost, or only Closed Lost opportunities | Win-back | P3 |
| h | **SQL** | Not covered above, score ≥ 60 | Enterprise Sales if size ≥ 200, else Inside Sales | P1 if score ≥ 80, else P2 |
| i | **MQL** | Not covered above, score ≥ 30 | Marketing Nurture | P2 |
| j | **Dormant** | Has had activity, but none in the last 90 days | Reactivation | P3 |
| k | **Subscriber** | Everything else (captured, little or no engagement) | Marketing Nurture | P3 |

The lead **score** is built from activities: each activity earns its weight
(web_visit 1, email_open 1, form_submit 5, call 8, meeting 15, demo_request 25)
times a recency factor (×1.0 in the last 30 days, ×0.5 for 31–90 days, ×0.25
older), summed and capped at 100. Recent high-intent actions (a demo request, a
meeting) are what a sales rep actually cares about, so they dominate; a visit
from a year ago barely moves the score.

## Why each team owns its stage

- **Service** owns *Customer at risk* because an unhappy paying customer is the
  most expensive thing to lose; a support problem must be solved before anyone
  sells to them. This is why it sits at the very top of the precedence list.
- **Renewals** own the *Renewal window* so revenue already won is protected
  before the contract lapses.
- **Win-back** owns *Lapsed customer* and *Lost*: both are "we had them (or
  nearly had them) and lost them", a re-acquisition motion, not a new sale.
- **Customer Success (Onboarding)** owns *Onboarding* because the first weeks
  decide whether a new customer stays.
- **Account Management** owns *Active customer* for steady-state upsell and care.
- **Enterprise vs Inside Sales** split *Opportunity* and *SQL* by company size,
  because large accounts need a different (slower, higher-touch) sales motion.
- **Marketing Nurture** owns *MQL*, *Subscriber* and *Disqualified*: leads that
  are not yet sales-ready, or that should only receive low-cost marketing.
- **Reactivation** owns *Dormant*: previously engaged leads who have gone quiet
  and need a re-engagement campaign, not a sales call.

## When a lead fits several stages (precedence)

A lead can easily match several conditions — a customer can have both an open
ticket and a contract ending soon. The pipeline checks the stages **in the
order a to k and the first match wins**, so every lead gets exactly one stage
and one team. The order encodes business value:

1. **Protect revenue you already have** before chasing new revenue: customer
   stages (a–e) are checked before any prospect stage.
2. **Within customers, urgency wins**: a service risk beats a renewal, a
   renewal beats a lapse, and so on.
3. **A real buying signal beats a model score**: an open opportunity (f) is
   checked before the SQL/MQL score bands (h, i).
4. **An explicit human decision beats a score**: Lost/Disqualified (g) is
   checked before the score bands, so we do not keep selling to a lead a rep has
   already closed out.

In this dataset the precedence matters: 12 customers are inside the 90-day
renewal window, but 3 of them also have a risky ticket, so they correctly go to
**Service** first and only 9 reach **Renewals**.

## Assumed business rules (and the question I would ask)

1. **A lead with an order is a customer, even if `lead_status` still says
   otherwise.** Two "Converted" leads had no order, and some customers were not
   marked Converted; I trust the order, not the status.
   *Ask:* "Is an order the single source of truth for 'customer', or can status
   override it (e.g. a manual downgrade)?"

2. **A lead with no activity at all is a *Subscriber*, not *Dormant*.** Dormant
   should mean "went quiet after being engaged". 28 surviving leads have zero
   activities; treating them as Dormant would flood Reactivation with people who
   were never active. (This is a deliberate change from the first-draft rule,
   which sent any lead with no activity in 90 days to Dormant.)
   *Ask:* "Should a never-engaged lead be reactivated, or nurtured as a new
   subscriber?"

3. **The renewal window is 90 days and onboarding is the first 30 days.** These
   are standard SaaS defaults but every company picks its own.
   *Ask:* "What notice period do Renewals actually need, and how long is a new
   customer formally 'onboarding'?"

4. **"Risky ticket" = Escalated (any severity) OR Open/Pending + High.** The
   brief treated any escalation as urgent and High severity as the bar for
   non-escalated tickets. A Medium open ticket does not make a customer "at risk".
   *Ask:* "Does an open Medium-severity ticket count as at-risk, or only High and
   escalations?"
