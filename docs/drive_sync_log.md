# Real Google Drive test run (30 Dec 2026)

Setup:
- `sample_data/drive_upload/` was uploaded to a Drive folder `Nimbus_RAG_Test`, keeping its subfolders.
- `Compliance_Policy` and `Leave_Policy` were converted to Google Docs.
- The folder was shared (Viewer) with a service account, and `DRIVE_AUTH=service_account` was set.

## 1. First sync: `POST /sync-drive`

```json
{
  "added": [
    {"file": "Edge_Cases/Supplier_Email.txt", "chunks": 1},
    {"file": "Edge_Cases/Cafeteria_Notice_latin1.txt", "chunks": 1},
    {"file": "SOPs/IT_Security_SOP.txt", "chunks": 1},
    {"file": "HR/Employee_Handbook.pdf", "chunks": 30},
    {"file": "HR/Leave_Policy", "chunks": 1},
    {"file": "Policies/Compliance_Policy", "chunks": 1},
    {"file": "Policies/Travel_Expense_Policy.pdf", "chunks": 5},
    {"file": "Policies/Refund_Policy.pdf", "chunks": 1}
  ],
  "updated": [], "renamed": [], "deleted": [], "unchanged": 0,
  "skipped": [
    {"file": "Restricted/", "reason": "folder excluded by DRIVE_EXCLUDE_FOLDERS"},
    {"file": "Archive/", "reason": "folder excluded by DRIVE_EXCLUDE_FOLDERS"},
    {"file": "Edge_Cases/Office_Photo.png", "reason": "unsupported type image/png"},
    {"file": "Edge_Cases/Empty_Notes.txt", "reason": "no extractable text (file is empty)"},
    {"file": "Edge_Cases/Vendor_Agreement_Scanned.pdf", "reason": "no extractable text (scanned image PDF? OCR is not enabled)"},
    {"file": "Edge_Cases/Corrupt_Report.pdf", "reason": "could not open PDF (file is corrupt or not a PDF)"},
    {"file": "Edge_Cases/Board_Minutes_Locked.pdf", "reason": "PDF is password-protected"}
  ],
  "documents": 8, "chunks": 41, "duration_s": 15.79
}
```

All 11 sample questions were then asked. Their answers are in [sample_outputs.md](sample_outputs.md).

## 2. Second sync, with nothing changed

```json
{"added": [], "updated": [], "renamed": [], "deleted": [], "unchanged": 8, "documents": 8, "chunks": 41}
```

## 3. Sync changes, following `sample_data/sync_changes/INSTRUCTIONS.txt`

The two metadata changes were synced together:
- `SOPs/IT_Security_SOP.txt` was renamed to `SOP-SEC-014.txt`.
- `HR/Leave_Policy` was moved to the Drive trash.

```json
{"added": [], "updated": [],
 "renamed": [{"from": "SOPs/IT_Security_SOP.txt", "to": "SOPs/SOP-SEC-014.txt"}],
 "deleted": [{"file": "HR/Leave_Policy"}],
 "unchanged": 6, "documents": 7, "chunks": 40}
```

The rename was applied in place, without re-embedding.
- "What does SOP-SEC-014 cover?" now returns sources `["SOP-SEC-014.txt"]`.
- "How many earned leaves does an intern get?" now returns "I couldn't find this information in the available documents."

Next, a new version of `Policies/Refund_Policy.pdf` was uploaded (`sync_changes/Refund_Policy.pdf`). It kept the same file ID; Drive's `md5Checksum` changed and `version` went from 5 to 6.

```json
{"added": [], "updated": [{"file": "Policies/Refund_Policy.pdf", "chunks": 1}],
 "renamed": [], "deleted": [], "unchanged": 6, "documents": 7, "chunks": 40}
```

"What is our refund policy?" changed from **14 days** (v2.0) to **10 days** (v3.0):

```json
{"answer": "Our refund policy is as follows: customers may request a refund within 10 days of delivery, with conditions that items must be unused and in original packaging, and perishable goods and gift cards are not refundable. [1]",
 "sources": ["Refund_Policy.pdf"]}
```
