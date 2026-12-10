# Accountant processing workspace

Implemented for ADMIN and ACCOUNTANT users. Project managers cannot use these APIs;
admin user-preview remains read-only. Lists include only financial requests whose
approval quorum completed and which are not queued or resolved. They cover all
projects and the general budget, independently of the project selector.

## Accounting sequence and scope

1. Review the original invoice, the foundation as buyer, expenditure eligibility,
   project, personal payment evidence for reimbursement and duplicate warnings.
2. Select an adopted expense account, the creditor's liability account and the
   classified bank ledger account. Confirm economic transaction date, accounting
   period, due date and verified payment instructions. The person being reimbursed
   is the creditor for reimbursement; the supplier is the creditor for a transfer.
3. Generate and review Wn expense / Ma liability. Queueing saves an unnumbered
   DRAFT and invoice linkage, without posting, paying or changing the cash balance.
4. From the queue, explicitly confirm permanent expense/liability posting. Numbering,
   PLN balance validation and immutable POSTED storage use existing ledger guards.
5. Export selected posted, unexported domestic PLN transfers to Elixir-0. Download,
   import and authorize them at the bank. Export never means paid.
6. After actual execution, retain the bank evidence file, enter its reference and
   actual payment date, review the warning and post Wn liability / Ma bank. This is
   a separate permanently numbered entry, linked to the invoice. The request becomes
   COMPLETED and its requester is notified.

A consumed catering purchase is an expense, not a new retained asset. Equipment,
inventory, prepaid event costs, advances, recoverable VAT, partial claims, foreign
currency valuation/FX differences and other classifications require separate
accounting. The initial automatic template deliberately accepts only a full PLN
invoice with a retained source attachment and an explicit ordinary-expense/no-VAT-
recovery certification. No account is inferred just from a title or account code.

The queue stores reviewed payment instructions encrypted, including the association
between a physical bank account and its ledger account. Accounts can be added by
finance users, with optional compatible CASH/PAYABLE report classifications; the
foundation must adopt its chart and creditor analytics in its accounting policy.

## Rejection and manual completion

A finance reviewer may reject an unqueued request, or a queued unposted draft,
with a mandatory reason. Approval history and drafts remain retained; the effective
status becomes CLOSED and the requester receives the reason. A posted liability
cannot be removed through rejection: correction/settlement is a separate accounting
operation. No correction API is introduced here.

Manual completion requires two existing POSTED entries, a matching invoice reference,
project/currency/principal, a liability credited by recognition and debited by
settlement, a classified bank credit, matching payment date/accounting date/bank
reference, and a retained bank-evidence file. It records links and a completion
notice without generating additional journals. For queued requests the recognition
must be the queue's entry. Already-linked payment entries/recognition evidence may
not be reused for another full claim. This first matching rule supports a full,
separately identifiable payment; aggregated/partial/split-currency settlements need
an expanded allocation model.

## Elixir-0

The exporter follows PKO's **iPKO biznes ELIXIR-O version 16** ordinary domestic
transfer specification: type 110, ordinary priority 0, document 51, amount in integer
grosze, validated NRB, ISO-8859-2, quoted fields and CRLF. Beneficiary/payer names use
two 35-character lines and addresses the following two lines. Invalid or unencodable
text is refused rather than silently changed. BLIK phone payments and international
transfers are excluded. BLIK can be paid manually and reconciled with bank evidence.
The foundation's specific small-firm iPKO service must support the relevant file
import; a successful application test is not a live-bank acceptance test.

Each queued payment can belong to one retained export. Client tokens make identical
export retries idempotent. Exact encrypted bytes and SHA-256 are retained; repeat
download returns the same batch, not a new instruction. Re-importing that file at
the bank could still duplicate a payment: verify bank status and do not re-import.
Failed/rejected bank batches and safe reissue/cancellation require later reconciliation
work; the current UI does not pretend that export proves bank acceptance.

## Retention and periods

Queue plans, bank exports, export memberships, uploaded bank originals and final
resolutions are append-only. Bank evidence is limited to 20 MiB, encrypted with the
persistent app key, checksum-verified and downloaded as an inert attachment. Only
finance users can access bank files, because a statement can contain other people's
data. Message bodies are encrypted at rest and rendered inertly.

`accounting_period_locks` prevents posting in a closed accounting month at both API
and ledger-trigger levels. There is no UI to open/close periods yet; year closure,
reopening authority and chief-accountant correction permissions remain separate
work. An operation's historical date is not automatically replaced by today's date.

Migration 0012 and updated runtime grants are required. No historical request,
source file, approval or existing posted journal is rewritten. Downgrade refuses to
discard retained processing records.

## Legal design references (reviewed 2026-12-09)

- [Accounting Act, 2026 consolidated text](https://isap.sejm.gov.pl/isap.nsf/download.xsp/WDU20260000522/T/D20260522L.pdf):
  articles 6, 10, 20–25, 30 and 71–74 underpin period-based recognition, documented
  accounting methods, checked evidence, traceability of automatic entries, immutable
  computer-ledger corrections, FX valuation and retention. This implementation is
  one workflow, not a certification of the entire foundation's compliance.
- [Official KSeF guidance](https://ksef.podatki.gov.pl/ksef-news/wystawianie-i-otrzymywanie-faktur/):
  invoice delivery/processing in KSeF does not replace the foundation's accounting.
- [PKO Elixir-O specification](https://www.pkobp.pl/media_files/f624fb66-22a9-4a90-80b0-aae09b8afd29.pdf):
  domestic bank-instruction format; a payment instruction is not settlement evidence.

## KSeF integration backlog

The details screen currently shows an explicitly unavailable search action and no
fabricated match. Later implementation must:

- Fetch invoices using the foundation's authorized KSeF identity; match exact KSeF
  ID first, then seller NIP, normalized seller document number, document date,
  currency and gross amount. Buyer NIP must match the configured foundation.
- Show matching original structured invoice and readable rendition beside the
  request, provenance, KSeF identifier/receipt timestamp and match/conflict reasons.
- Offer “find automatically” on demand, with review for ambiguous/no match. Never
  silently overwrite a submitted original or approved beneficiary details.
- Keep an explicit confirmed request–invoice link, retained source/hash and audit;
  deduplicate the same invoice across requests and manual/automatic bookkeeping.
- Treat corrections, offline modes, unavailable KSeF and invoices legitimately
  outside KSeF explicitly. Source retrieval is necessary before enabling automatic
  accounting for lookup-only requests. Supplier bank details are not automatically
  proof of entitlement to reimburse an individual.
