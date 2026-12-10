# Budget workspace

Project managers start on Budget and can select only their assigned projects in
this workspace. Admins and accountants retain financial access to all projects and
can also select All projects, General budget (no project), or Whole foundation.
All projects excludes the general budget. Whole foundation includes both.
The balance panel fills the available workspace width. Its large number is current
allocated cash, already net of posted payments. The smaller "Including unpaid
invoices" amount is the remaining balance after pending invoice amounts; paid
invoices are never deducted a second time.

The single transaction list combines settled cash movements (green Paid) and
remaining unpaid invoice amounts (yellow Unpaid). Increases are green and decreases
are red. Each row shows its invoice/document number and actual posting date/time
in Europe/Warsaw; a bank execution timestamp is not inferred. Rows run from oldest
to newest. A partially settled invoice has settled payment rows and a separate
unpaid remainder. Searching and "Only unpaid" apply to the entire authorized feed
before pagination and never change either headline balance.

The general budget is the existing `journal_lines.project_id IS NULL` scope; it is
not a fabricated project or a separate legal entity. Archived projects remain readable.

## Measures and source data

Allocated cash is the debit-minus-credit balance of explicitly classified cash/bank
asset accounts, for posted entries through the selected accounting date. It includes
opening balances only if those have actually been posted. Receivables, revenue,
expenses, unposted payment requests and planned budgets are not cash.

Unpaid invoices are the credit-minus-debit balances of supplier-payable lines
matched to an invoice. Matched partial payments reduce the remaining invoice amount.
The projection subtracts these outstanding book values from allocated cash. For a
multi-project invoice it includes only the selected project's liability and settlement
lines, never another project's share. Actual foreign-currency payments can differ
because of settlement exchange rates and fees. Existing stored PLN amounts and rates
are used; a report never revalues historical entries using today's NBP rate.

Only posted invoices and settlements are included. Invoice entry/import, invoice
attachments/KSeF retrieval, payment requests, payment approval and bank reconciliation
are later workflows; this change adds their read-side metadata and matching model,
not fabricated invoices or a manual override of balances. Accounting/import services
must register invoices and link their itemized payable lines when those workflows
are implemented. A payment settling several invoices needs a separate payable line
for each invoice. Payment allocations must use the same project dimensions as the
liabilities they settle.

`payable_invoices` stores invoice number, supplier, currency, due date and creator.
`invoice_ledger_links` matches individual liability/settlement lines to invoices,
with creator and timestamp. Matching can be recorded after posting without changing
the posted journal. Database checks require matching currencies; linked invoice
metadata is protected against rewriting. Monetary values remain in the journal.
Unmatched payable lines or inconsistent currency/PLN settlements make the invoice
total and projection unavailable, with a visible explanation. An incomplete list
is never presented as a reliable zero liability. Draft-only and future-dated entries
are excluded from the current view.

Amounts use PostgreSQL NUMERIC and Python Decimal (64-digit aggregation context).
API amounts are decimal strings; the browser formats them using BigInt, without
binary-floating-point financial arithmetic. Search, pagination and display order do
not change totals or historical running balances.

## Setup and endpoints

Apply migration `0005` and reapply `backend/deployment/runtime-grants.sql` if using
a restricted runtime role. `./devrun.sh` applies migrations at startup. No chart of
accounts, classifications, balances or invoices are seeded into the application DB.

An admin or accountant selects the adopted chart's real cash/bank accounts (ASSET)
and supplier payable accounts (LIABILITY) under **Budget → Report accounts**.
Classification is explicit: the application never guesses from account-number
prefixes or treats all asset accounts as cash. Unsettled payment-processor receivables
must not be classified as available cash. Classification changes are audited and
apply to the report's whole history. Mapping versioning is not implemented.
Until classified, unknown balances display a dash rather than an invented zero.

- `GET /api/budget?scope=UUID|projects|general|foundation`: scoped report, invoices,
  totals and history. `as_of` defaults to today's date in Europe/Warsaw. Search `q`
  is limited to 160 characters. Activity has `offset` and `limit` (maximum 100);
  `unpaid_only=true` filters pending invoice rows before pagination. The response
  retains the prior `history` fields and adds the unified chronological `activity`.
- `GET /api/budget/accounts`: current classifications and suitable chart accounts,
  available only to admins/accountants.
- `PUT /api/budget/accounts`: replaces classification using `cash_account_ids` and
  `payable_account_ids`; requires accounting permissions, session and CSRF validation.
  Preview mode cannot change configuration.

Project scope is authorized before querying or searching financial data. Managers
cannot request aggregate/general scopes, another project's invoices, or account
configuration. Preview uses the selected user's effective permissions. Financial
records are never loaded into the browser for client-side authorization/filtering.
Search is accent-insensitive (including Polish ł) and tolerates minor word typos;
it covers only history already inside the authorized scope. No database extension
or external search service receives financial data.

## Recording an internal funding allocation

The foundation must adopt the analytical treatment and supporting-document rules in
its accounting policy. Articles 10, 15–16 and 20–21 cover the policy, double entry,
auxiliary records and internal evidence: [Accounting Act, codified text](https://eli.gov.pl/api/acts/DU/2026/522/text/U/D20260522Lj.pdf).
The law does not prescribe a universal project budget account or a special tax
invoice for reallocating the foundation's own cash.

For this model, a possible accountant-approved analytical reclassification of
250 PLN on the same bank account is:

| Side | Adopted cash/bank account | Project dimension | PLN |
| --- | --- | --- | --- |
| Wn / debit | e.g. 130-01 | Destination project | 250.00 |
| Ma / credit | the same account | General budget (NULL) | 250.00 |

Use a documented internal allocation decision/PK, with source, destination, amount,
date, purpose and authorized approval. A distinct internal entry type such as `ALOC`
can separate it from actual bank-statement movements. The existing journal posting
service supplies numbering, balance checks and immutable posting. Do not edit the
project tag of an already posted source receipt. This report reads the two analytical
legs: the project increases, the general budget decreases, and the whole foundation
is unchanged. There is no new external income, expense or physical bank transfer.
The accounting policy must also keep these reclassifications distinguishable in
bank reconciliation, rather than inventing matching bank-statement transactions.

This is an implementation proposal for the foundation's adopted analytics, not a
claim that every internal budgeting decision must enter the general ledger. A purely
planned spending reservation belongs in a management budget register instead. An
actual movement between two bank accounts is a separately evidenced bank operation.
Funding restrictions must be checked before approval: a bank balance or a project
tag does not establish that grant/donation funds are freely reusable. See
[NGO guidance on project changes](https://publicystyka.ngo.pl/jak-wprowadzic-zmiany-w-realizowanym-projekcie-oto-co-powinniscie-wiedziec-o-aneksach).

There is no transfer-posting button in this read-only manager workspace. Transfer
requests, approval, restricted-fund rules and accountant posting remain separate
workflows. The allocation pattern is covered by a posted-ledger reconciliation test.
