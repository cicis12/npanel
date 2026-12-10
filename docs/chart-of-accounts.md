# Chart of accounts and reports

Finance users (ADMIN / ACCOUNTANT) have a **Zarządzanie kontami** workspace.
Project managers cannot access account definitions, account ledgers or the
foundation-wide trial balance. Admin preview uses the effective user's permissions
and cannot save changes.

## Configuration and defaults

Migration 0014 adds the ten requested starter codes (130, 201, 202, 225, 401, 402,
409, 701, 705, 840) with their supplied Polish names and initial accounting types.
New starter accounts have **Szczegóły nieuzupełnione / Details not set** status.
Code conflicts preserve existing chart definitions and journals; existing accounts
remain enabled rather than retroactively invalidating their history.

Each accordion row allows editing code, name, accounting type, purpose/usage rules,
and optional CASH/PAYABLE budget classification. The purpose text is optional;
explicitly confirming the checked configuration enables the account. Article 10
requires classification and subsidiary-account rules in the foundation’s adopted
accounting policy, not a separate mandatory text field on each account. Those rules
may be documented centrally without duplicating them here. Newly created custom
accounts start incomplete too. The initial type for 225 is LIABILITY and can be
changed before use; these are suggestions to review, not a mandatory national chart.

Incomplete accounts are omitted from posting selectors. The posting service rejects
them, and database guards also reject journal-line insertion and final posting.
Posted account identities (code/name/type) remain locked by existing ledger guards.
The management API also locks readiness and budget classification once used in
posted entries; the purpose text can be supplemented. Saves are audited. Account
changes must follow the foundation's adopted and versioned accounting policy.

## Account ledger

**Zobacz księgę konta** opens a separate view of posted lines on that account,
ordered by accounting date, journal position and stable line ID. It shows the
journal number, document reference, description, document/operation/accounting dates,
PLN debit/credit and running balance. Original currency, rate and reference are
shown for foreign-currency lines. Expanding a record shows all lines of its journal.
Pagination preserves the running balance across pages; drafts are excluded.

## Trial balance

**Pokaż podsumowanie kont** renders **Zestawienie obrotów i sald** for the selected
period, with an explicit fiscal-year-start date (the UI initially suggests January
1; users must select the foundation's actual fiscal year). It includes all accounts,
even incomplete and unused ones, in code order, in PLN:

- Fiscal-year opening debit/credit balances.
- Balance immediately before the selected period.
- Debit/credit turnover for the period.
- Debit/credit turnover from the fiscal-year start through the period end.
- Closing debit/credit balances and totals, with an imbalance warning.

Opening balances derive from earlier posted movements plus BO entries dated on
the selected fiscal-year-start date. Those BO entries do not count as turnover.
Reports do not invent opening balances or perform year-end closing. Earlier years
must have correct closing entries. Rows represent the actual posting accounts;
there is no inferred parent/child rollup that would double-count analytical codes.
A report timestamp identifies when the live report was generated; these are live
views, not immutable period-close snapshots.

Settlement accounts need properly designed counterparty/analytical accounts. This
initial report nets within each actual posting account; it must not be used to
justify offsetting unrelated receivables and liabilities on a single broad code.
Expanded counterparty balances and financial-statement presentation remain further
work.

[Accounting Act, Article 18](https://isap.sejm.gov.pl/isap.nsf/download.xsp/WDU20230000120/U/D20230120Lj.pdf)
provides the opening/turnover/year-to-date/closing structure. The chosen chart,
analytical breakdown, fiscal year and opening/closing procedures still need to be
adopted in the foundation's accounting policy.

Apply migration 0014 and updated restricted-runtime grants. Downgrade refuses to
remove posted accounting data or configured chart definitions. A pristine, unused
starter chart may be removed during an empty-schema migration round trip.
