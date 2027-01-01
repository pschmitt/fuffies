# Statements

**Get statement** on the Wealth page, next to *Export CSV* when the transactions of
one account are listed, and in the search (`Ctrl K`) gives you a statement of any
account except investments, for a month, a year or any other period.

## From the bank

If a [watched folder](sources.md#watched-folders) has files for the account and the
period, they are listed first, PDF files before the others. You get the file as it is.
Only files that the folder has read are offered, and only while their content is the same.

For accounts at [BoursoBank and LCL](sources.md#boursobank-and-lcl), Fuffies also gets the
PDF statements from the bank itself and keeps them in its database. They are listed the
same way, unless a folder has the one for the same period.

## Made by Fuffies

For every period, also without a file from the bank:

| Format | For |
| --- | --- |
| PDF | reading, printing, sending |
| CSV | spreadsheets; with a running balance, names and categories as in Fuffies |
| CAMT.053 | accounting software (ISO 20022, version 08) |
| OFX | finance apps |
| QIF | older finance apps; has no balance |

These are made from your transactions and say so: they are not issued by the bank, so
an office that asks for a bank statement may refuse them. Opening balance plus
transactions is always the closing balance. If files of a closed account are missing,
the difference is listed as *Not covered by any statement*.

Amounts in PDF and CSV files use the decimal sign of your browser's language.

## API

| Request | Answer |
| --- | --- |
| `GET /api/v1/accounts/{id}/statements?from=2026-01-01&to=2026-01-31` | balances, formats, files from the bank |
| `GET /api/v1/accounts/{id}/statement.pdf?from=…&to=…` | the statement; also `csv`, `xml` (CAMT), `ofx`, `qif`; `decimal=,` for a comma |
| `GET /api/v1/statements/{id}` | one of the files from the bank |
