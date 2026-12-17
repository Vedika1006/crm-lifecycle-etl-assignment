-- =====================================================================
-- Part C: analytics on output/warehouse.db
-- Run against the latest lifecycle snapshot (as-of date below).
-- Every query uses the newest as_of_date, so older snapshots are ignored.
-- =====================================================================

-- Q1: How many leads sit in each lifecycle stage?
-- Stage counts are for survivors only (one row per person after de-duplication).
SELECT stage,
       COUNT(*) AS leads
FROM lead_lifecycle
WHERE as_of_date = (SELECT MAX(as_of_date) FROM lead_lifecycle)
GROUP BY stage
ORDER BY leads DESC, stage;

-- RESULT (12 rows)
-- stage             leads
-- Subscriber        101
-- MQL               24
-- Opportunity       23
-- Active customer   16
-- Lapsed customer   15
-- Onboarding        15
-- Disqualified      11
-- Dormant           10
-- Renewal window    9
-- Customer at risk  7
-- Lost              7
-- SQL               2

-- Q2: Workload (lead count) per team and priority.
SELECT team,
       priority,
       COUNT(*) AS leads
FROM lead_lifecycle
WHERE as_of_date = (SELECT MAX(as_of_date) FROM lead_lifecycle)
GROUP BY team, priority
ORDER BY team, priority;

-- RESULT (14 rows)
-- team                           priority  leads
-- Account Management             P3        16
-- Customer Success (Onboarding)  P2        15
-- Enterprise Sales               P1        10
-- Enterprise Sales               P2        1
-- Inside Sales                   P1        13
-- Inside Sales                   P2        1
-- Marketing Nurture              P2        24
-- Marketing Nurture              P3        112
-- Reactivation                   P3        10
-- Renewals                       P1        5
-- Renewals                       P2        4
-- Service                        P1        7
-- Win-back                       P2        15
-- Win-back                       P3        7

-- Q3: Customer lifetime value (sum of all order amounts) for customers whose
-- contract ends inside the 90-day renewal window after the as-of date.
-- A customer is in the window when their LATEST contract end is after the
-- as-of date and within 90 days of it. The second number counts how many of
-- these customers the pipeline actually put in the "Renewal window" stage.
WITH snap AS (
    SELECT MAX(as_of_date) AS as_of FROM lead_lifecycle
),
customer_end AS (
    SELECT lead_id, MAX(contract_end_date) AS latest_end
    FROM clean_orders
    GROUP BY lead_id
),
in_window AS (
    SELECT ce.lead_id
    FROM customer_end ce, snap s
    WHERE ce.latest_end > s.as_of
      AND ce.latest_end <= date(s.as_of, '+90 day')
)
SELECT COUNT(DISTINCT w.lead_id) AS customers_in_window,
       ROUND(SUM(o.amount), 2) AS renewal_window_lifetime_value,
       SUM(CASE WHEN lc.stage = 'Renewal window' THEN 1 ELSE 0 END) AS routed_to_renewal_stage
FROM in_window w
JOIN clean_orders o ON o.lead_id = w.lead_id
JOIN lead_lifecycle lc ON lc.lead_id = w.lead_id
     AND lc.as_of_date = (SELECT as_of FROM snap);

-- RESULT (1 rows)
-- customers_in_window  renewal_window_lifetime_value  routed_to_renewal_stage
-- 12                   423000.0                       9

-- Q4: Which lead source gives the best share of SQL-or-better leads?
-- "SQL or better" = SQL, Opportunity, or any customer stage.
SELECT l.source,
       COUNT(*) AS leads,
       SUM(CASE WHEN lc.stage IN ('SQL', 'Opportunity', 'Customer at risk', 'Renewal window',
                                  'Lapsed customer', 'Onboarding', 'Active customer')
                THEN 1 ELSE 0 END) AS sql_or_better,
       ROUND(100.0 * SUM(CASE WHEN lc.stage IN ('SQL', 'Opportunity', 'Customer at risk', 'Renewal window',
                                                'Lapsed customer', 'Onboarding', 'Active customer')
                              THEN 1 ELSE 0 END) / COUNT(*), 1) AS sql_or_better_pct
FROM clean_leads l
JOIN lead_lifecycle lc ON lc.lead_id = l.lead_id
     AND lc.as_of_date = (SELECT MAX(as_of_date) FROM lead_lifecycle)
GROUP BY l.source
ORDER BY sql_or_better_pct DESC, leads DESC;

-- RESULT (7 rows)
-- source       leads  sql_or_better  sql_or_better_pct
-- Paid Search  34     15             44.1
-- Referral     34     14             41.2
-- Website      40     15             37.5
-- Trade Show   30     11             36.7
-- Webinar      34     11             32.4
-- Outbound     32     10             31.3
-- Partner      36     11             30.6

-- Q5: Customers with a high-severity open ticket (status not Closed), ranked by value.
-- Value = sum of all order amounts for the customer.
WITH customer_value AS (
    SELECT lead_id, SUM(amount) AS customer_value
    FROM clean_orders
    GROUP BY lead_id
)
SELECT l.lead_id,
       l.first_name || ' ' || l.last_name AS customer,
       l.company,
       COUNT(t.ticket_id) AS open_high_tickets,
       cv.customer_value
FROM clean_tickets t
JOIN clean_leads l ON l.lead_id = t.lead_id
JOIN customer_value cv ON cv.lead_id = t.lead_id
WHERE t.status <> 'Closed'
  AND t.severity = 'High'
GROUP BY l.lead_id, l.first_name, l.last_name, l.company, cv.customer_value
ORDER BY cv.customer_value DESC, l.lead_id;

-- RESULT (7 rows)
-- lead_id  customer     company               open_high_tickets  customer_value
-- L0118    Isha Kapoor  Pioneer Finance 91    1                  120000.0
-- L0139    Emma Singh   Apex Foods 36         1                  60000.0
-- L0175    Nina Mehta   Summit Labs 79        1                  60000.0
-- L0228    Hana Khan    Apex Health 48        1                  24000.0
-- L0133    Rohan Brown  Cedar Studio 72       1                  12000.0
-- L0037    Kabir Roy    Pioneer Logistics 58  1                  5000.0
-- L0123    Dev Patel    North Finance 65      1                  5000.0
