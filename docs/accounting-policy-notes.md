# Accounting-policy drafting notes

Working record for the foundation's future Polish accounting policy and supporting
procedures. These are implementation decisions and open items, not an adopted policy
or a statement that the application is ready to act as complete statutory books.
Maintain this file as further accounting workflows are developed.

## Decisions and topics already identified

| Topic | What the policy/procedure must specify | Current implementation |
| --- | --- | --- |
| Chart and project analytics | Adopted synthetic/analytical accounts, project dimensions, general/non-project funds, separation of paid public-benefit activities; no assumption that a model chart is universally prescribed. | Accounts have adopted codes and project tags; general uses a NULL project. |
| Internal allocation of cash | Who may allocate unrestricted funds, supporting internal decision/PK, analytical posting scheme, treatment in bank reconciliation, funding restrictions and project approval snapshots. Pure spending reservations belong in management budgets. | Read-only budget supports analytical reclassification; no automatic transfer posting. See budget-workspace.md. |
| Budget interpretation | Cash/bank classifications, supplier payable classifications, opening balances, partial settlements, unmatched items, historical report scope and restrictions on using earmarked funds. | Cash is posted debit minus credit. Projection deducts remaining matched liabilities; requests do not change balances. |
| Foreign currency | Recognition, settlement, actual conversion, carrying-value settlement, FX differences, closing revaluation, reimbursement of personally converted expenses and transaction fees; record the source and legally relevant date for each rate. | Decimal/NUMERIC and recorded historical values. Reimbursement submission captures request and document currencies separately; accountant determines valuation later. |
| Journal and periods | Fiscal year, journal types/numbering, document and operation dates, approval/posting responsibilities, period close, corrections and reversals. | Drafts are unnumbered; posted journal entries/lines are immutable and receive monthly type/year/month/number plus a continuous journal position. Period-close workflows are pending. |
| Evidence and originals | Supporting-document requirements, buyer identity/NIP, original versus copy, legibility, provenance, internal certification, personal payment evidence, accountant verification, duplicate/partial-claim handling and corrections. | Original uploaded invoice bytes and checksum are retained privately. A submitted request is not an approved expense or posted invoice. |
| Personal reimbursements | Authorized purchases, requester declaration that the expense was already paid personally, beneficiary verification, partial claims, supporting bank evidence, approval policy, self-approval where allowed, accountant review, scheduling and confirmation of actual payment. | Project submissions are scoped to assigned projects. General-budget submissions are for admins/accountants only. Submission is recorded for later review and does not authorize or send a payment. |
| Approval changes | Snapshot ALL/ANY and the project's approvers on submission, reassignments when an approver leaves, delegated signatories and independent checks before payment. | Project ALL/ANY and required approvers are snapshotted. Required requesters auto-accept; general requests require any active admin. Decisions and routing are retained in history. |
| KSeF | Foundation identity and permissions, receipt date versus issue date, offline/failure modes, retrieval and document matching, duplicate prevention, access controls and verification of buyer/gross/currency before posting. | KSeF option records a lookup request, not proof of retrieval or verification. Keep seller NIP, issue date, seller invoice number, gross amount/currency and optional KSeF number. |
| Payment channels | Bank product/capabilities, beneficiary checks, approval versus export versus execution, ELIXIR-0 limits, international data requirements and manual BLIK handling. | Method selection records instructions only. A BLIK phone number is not an ELIXIR bank-account destination; no payment is automatically sent. |
| Data protection and retention | Retention periods and legal holds, original evidence, read permissions, encryption keys and rotation, uploaded-file handling, access/audit records, vendor jurisdiction/contracts, backups and restoration tests. | Private S3-compatible/local development storage; authenticated downloads; payout details encrypted with the application's persistent encryption key. Deployment/retention procedures remain to be adopted. |

## Reimbursement settlement distinction

When the requester has already paid the vendor, the later accounting workflow must
identify the settlement owed to that person rather than create a second payment to
the vendor. Determine the person's legal relationship (employee, volunteer, board
member or other authorized person), appropriate settlement analytics, payment evidence
and expense recognition under the adopted policy. Existing postings must be matched
or reclassified through a documented workflow instead of booking the same cost twice.
Submission alone does not establish an approved liability or a VAT entitlement.
See [NGO guidance on reimbursing documented volunteer expenses](https://poradnik.ngo.pl/jak-wydawac-pieniadze).

## Receipt rule and current product scope

The Ministry of Finance states that NIP receipts cease to qualify as simplified
invoices from 1 January 2027. Earlier simplified invoices have date/amount and other
conditions, so there is no unconditional "receipt with NIP is always an invoice" rule.
The reimbursement form offers **invoice upload/photo or invoice in KSeF only**,
following the user's instruction to remove the receipt option. The request form no
longer asks managers to enter the buyer's NIP; verify the foundation's buyer identity
from the source invoice/KSeF document during accountant review.

Sources checked 8 December 2026:

- [MF: receipt treatment from 2027, question 17](https://ksef.podatki.gov.pl/ksef-news/zasady-obowiazywania-ksef-i-przepisy-prawne/).
- [Official KSeF application manual](https://ksef.podatki.gov.pl/media/i1ubiukl/aplikacja-podatnika-ksef-20-podrecznik-uzytkownika_25042026.pdf) for available lookup fields.
- [Accounting Act, codified text](https://eli.gov.pl/api/acts/DU/2026/522/text/U/D20260522Lj.pdf), especially policy, analytical records, evidence and retention.
- [Existing internal-allocation research and implementation notes](budget-workspace.md).

Before adoption, the foundation's authorized management/accountant must resolve the
open choices against its activities, contracts and then-current law. Operational
security, payment instructions and shopping guidance may be supporting procedures
rather than provisions of the accounting policy itself.


### Unpaid supplier transfer requests

- Distinguish an unpaid supplier invoice (`TRANSFER`) from a personally paid expense
  (`REIMBURSEMENT`); never treat a transfer request as evidence of personal payment.
- Obtain and verify supplier bank details during accountant payment preparation.
  The request form deliberately collects no reimbursement destination. Define the
  verification evidence and controls before implementing payment export.
- Check duplicates across both request types, supporting documents and posted books
  before approving/payment preparation. A submitted request alone does not post a
  payable or reduce cash; the existing posted-invoice model remains authoritative.

### Signature request documents

- Preserve submitted originals, including documents already containing signatures,
  and all detached signature components. Retain their checksum, purpose, project,
  requester and approval snapshots. Submission is not signature verification or
  approval and creates no ledger entry.
- Define how signed contracts or other supporting documents link to accounting
  evidence and how document-specific retention applies, including legal holds.
- The later signing policy must distinguish project approval from authority to
  represent/sign for the foundation. Specify signature types/providers, validation
  of pre-existing signatures, evidence retention, and original/signed version links
  before implementing qualified/trusted/personal signing.


### Request review history and accounting replies

- Keep submission confirmation, review status changes, reasons and accountant/admin
  replies with the original request reference, author and server timestamp. Protect
  history from rewriting; include encrypted message content and keys in backups.
- Distinguish readiness for approval from the project's required ALL/ANY acceptance
  and from accounting posting, bank payment or electronic signing. A review label
  alone must not serve as evidence of those actions.
- Require reasons for requests for clarification, review rejection and reopening.
  Define retention and access for signature documents now accessible to finance
  reviewers as part of request follow-up.

### Inbox read state

- Treat per-user read receipts as notification preferences. Reading a request or
  clearing its red dot does not approve it, accept a project decision, confirm a
  payment, or add an electronic signature. Preserve the separate request history
  and approval/signing evidence regardless of inbox state.

### Implemented request acceptance workflow (supersedes manual review labels)

- Project requests retain the submission-time ALL/ANY policy and required approvers.
  A requester who is a required approver is automatically accepted and receives no
  approval prompt. Record this automatic decision explicitly in history.
- General-budget requests use ANY active admin. Current admin authority is checked
  at decision time; new eligible admins may handle the pending queue.
- A valid rejection closes the pending request immediately and preserves the actor,
  reason and timestamp. A met quorum changes status to In progress and creates the
  accounting queue notice for payments or admin queue notice for signatures.
- ALL/ANY completion and rejection end the approval stage; late decisions cannot
  change it. Reading or marking a notice read never counts as acceptance.
- Preserve full originals, approval snapshots, encrypted decision reasons, routing
  notices and history. Old review labels alone are not approval evidence.
- This is internal approval to proceed with handling. Posting, payment execution,
  verification of accounting evidence/KSeF, representation authority and actual
  qualified/trusted/personal signing remain separate controls and later work.

### Accountant processing and payment reconciliation

- Adopt creditor analytics separately for personal reimbursements and supplier
  transfers. For an ordinary consumed catering expense, recognition is Wn cost /
  Ma amount owed; reimbursement is Wn amount owed / Ma bank. Do not invent a retained
  asset or recognize the same expense again when paying.
- Determine expense recognition/operation dates and periods independently of bank
  execution; specify treatment of future-event prepayments, equipment, inventories,
  advances, nonrecoverable/recoverable VAT and late invoices. Initial automation is
  restricted to a reviewed full PLN ordinary expense without VAT recovery.
- Specify who verifies buyer identity, purpose, personal-payment evidence, creditor
  identity, bank/ledger-account mapping and duplicate documents. Store the selected
  accounts, project, source evidence and the identifiable accountant's approval.
- Queueing creates drafts; final posting permanently numbers and locks journals.
  Bank export is an instruction only. Actual settlement needs bank evidence and a
  separate dated entry; BLIK is manually executed and cannot use Elixir-0.
- Manual completion requires posted-entry links and retained bank evidence, not an
  unsupported “done” flag. Correct posted mistakes with separate traceable entries.
  Chief-accountant designation/correction permissions and formal period/year closure
  still need configuration; the law does not itself assign corrections to an app role.
- Preserve exact bank batches and references; prevent new exports of the same queue
  payment. Define bank-rejection/cancellation/reissue, partial settlements, grouped
  statements, transaction fees and FX reconciliation before extending automation.
- Adopt retention/access rules for private bank statements; requester notifications
  need not expose the whole statement. Formal approval, accounting eligibility,
  grant eligibility and tax deductibility remain distinct checks.
- Future KSeF matching must verify source, buyer, identity, amount/currency and
  duplicates with explicit review; see [accountant workspace backlog](accountant-workspace.md).

### Chart configuration and trial balance

- Adopt/review the starter codes and names supplied by the foundation; specify
  account purposes, debit/credit recognition, creditor/customer analytics and the
  difference between paid, unpaid and administrative costs. Starter types are
  editable suggestions, and accounts remain unavailable until configured.
- Preserve used account identities and version the adopted chart/purpose rules.
  Existing chart records are preserved on code conflicts during default seeding.
- Define the actual fiscal year, BO evidence and year-end closing; reports must not
  treat a January 1 UI suggestion as an adopted fiscal-year decision.
- Reconcile posted journal turnover with the trial balance. Keep year-opening,
  period and year-to-date turnover and closing debit/credit totals distinct.
- Specify counterparty/analytic accounts for settlement balances. The initial
  report nets within a posting account; do not offset unrelated receivables and
  payables merely because they share a synthetic code such as 201/202/225.
- Reports are live posted-ledger views. Define signing, export, immutable period
  snapshots and retention as part of the future period-close procedure.


### Account description field — clarification (2026-12-10)

Article 10(1)(3)(a) requires the chart of accounts, adopted transaction-classification
rules and subsidiary-account rules/linkages to be documented in the accounting
policy; article 10(2) places written adoption and updates with the entity's head.
It does not prescribe a mandatory description box for every software account.
The app's purpose/usage text is optional and may summarize the rules or reference
the adopted policy. Leaving it blank does not remove the documentation obligation.
Account configuration still requires explicit confirmation before posting is enabled.
