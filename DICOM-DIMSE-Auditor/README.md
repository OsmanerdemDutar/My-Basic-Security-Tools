# DICOM DIMSE Configuration & Access Auditor

A lightweight Python command-line utility designed to verify how a DICOM server (PACS, VNA, Orthanc, DCM4CHEE, etc.) responds to core **DIMSE-C** network services (`C-FIND`, `C-GET`, `C-MOVE`, and `C-STORE`) in a fast, isolated, and repeatable manner.

---

## Key Capabilities

Access control in DICOM environments typically relies on IP allowlists, TCP port rules, and **AE Title** (Application Entity Title) policies. This tool lets you validate whether a target node's configuration behaves as expected with a single command:

* **Verification of Four Core DIMSE Services:** Checks query (`C-FIND`), direct retrieval (`C-GET`), third-party routing (`C-MOVE`), and storage acceptance (`C-STORE`) permissions in one run.
* **Isolated Association Architecture:** Each DIMSE operation establishes and releases its own independent DICOM Association and Presentation Contexts, ensuring a rejection in one service never pollutes subsequent checks.
* **In-Memory Synthetic Dataset Generation:** Never writes temporary `.dcm` files to disk; generates a minimal, standards-compliant `16x16` `MONOCHROME2` *Secondary Capture* DICOM dataset directly in memory for `C-STORE` testing.
* **Efficient Tag Iteration Loop:** When `--loop-tags` is enabled, tag-independent operations (`FIND`, `GET`, and `MOVE`) execute only **once**, while only `C-STORE` iterates over the target DICOM metadata tags—avoiding redundant network traffic.
* **Traceable Audit Markers:** Populates the target metadata tag with an `AUDIT_<Tag>` identifier or a custom prefix (`<callback-url>/HIT_<Tag>`) so test objects can be easily identified in server logs or administration panels.
* **Filterable Output:** Supports filtering output to display only accepted services (`-a`) or only rejected/failed operations (`-e`) for clean reporting.

---

## Execution Workflow

```mermaid
flowchart TD
    A["Parse CLI Arguments"] --> B["Run Query/Retrieve Checks (Once)"]
    B --> B1["C-FIND (STUDY / PatientID='*')"]
    B --> B2["C-GET (STUDY / StudyInstanceUID='*')"]
    B --> B3["C-MOVE (Dest: --move-dest)"]
    B1 & B2 & B3 --> C["Filter & Print Results"]
    C --> D{"Is --loop-tags enabled?"}
    D -- "No" --> E["Build Synthetic Dataset for Single Tag (--tag)"]
    D -- "Yes" --> F["Iterate Across 10 Default DICOM Tags"]
    E --> G["Send C-STORE & Print Result"]
    F --> G
```

---

## Requirements & Installation

> [!IMPORTANT]
> Because the script uses modern union and built-in generic type annotations (`str | None`, `tuple[bool, str]`), **Python 3.10 or higher** is required.

Install the required dependencies via `pip`:

```bash
pip install numpy pydicom pynetdicom
```

*(Note: The examples below assume the script is saved as `dicom_audit.py`; replace it with your actual filename if different.)*

---

## Command-Line Arguments

| Argument | Default | Description |
| :--- | :--- | :--- |
| `host` | *(Required)* | Target DICOM server IP address or hostname. |
| `-p`, `--port` | `11112` | Target DICOM TCP port. |
| `--aec` | `ORTHANC` | Target server's AE Title (*Called AE Title*). |
| `--aet` | `AUDIT_SCU` | Client's own AE Title (*Calling AE Title*). |
| `--move-dest` | `STORESCP` | Destination AE Title for the `C-MOVE` check. |
| `--tag` | `InstitutionName` | DICOM tag where the marker string is placed during `C-STORE`. |
| `--loop-tags` | `Disabled` | Iterates `C-STORE` once across each of the 10 default DICOM tags. |
| `--callback-url` | `""` *(Empty)* | Optional URL/prefix for the marker string (`<url>/HIT_<Tag>`). |
| `--timeout` | `5.0` | Network, ACSE, and DIMSE timeout in seconds. |
| `-a`, `--accepted` | `Disabled` | Display **only accepted** operations. |
| `-e`, `--error` | `Disabled` | Display **only failed or rejected** operations. |

> [!NOTE]
> `-a` (`--accepted`) and `-e` (`--error`) are mutually exclusive and cannot be combined. When neither flag is set, all operation results are printed.

---

## Usage Examples

### 1. Basic Audit (Default Settings)
Tests all four DIMSE services on port `11112` using the default `ORTHANC` Called AE Title:

```bash
python dicom_audit.py 192.168.1.50
```

### 2. Custom Port and AE Titles
Validate a PACS server with custom `Called AE`, `Calling AE`, and `C-MOVE` destination titles:

```bash
python dicom_audit.py 10.0.0.25 -p 104 --aec PACS_SCP --aet WORKSTATION1 --move-dest ARCHIVE_SCP
```

### 3. Show Only Accepted Services (`-a`)
Filter the output to list only permitted operations during quick verification:

```bash
python dicom_audit.py 192.168.1.50 -p 4242 --aec ORTHANC -a
```

### 4. `C-STORE` Check with a Specific Metadata Tag
Place the audit marker into `StudyDescription` instead of the default `InstitutionName` tag:

```bash
python dicom_audit.py 192.168.1.50 --tag StudyDescription
```

### 5. Iterate Across All Default Tags (`--loop-tags`)
Runs `FIND`, `GET`, and `MOVE` once, then performs `C-STORE` across all 10 default metadata tags:

```bash
python dicom_audit.py 192.168.1.50 --loop-tags
```

### 6. Custom Marker Prefix (`--callback-url`)
Format tag markers with a custom prefix (`http://10.10.10.5:8000/HIT_<Tag>`) instead of `AUDIT_<Tag>`:

```bash
python dicom_audit.py 192.168.1.50 --loop-tags --callback-url http://10.10.10.5:8000
```

---

## Sample Output & Status Interpretation

Example output when executed with `--loop-tags`:

```text
find denendi : kabul edildi + records returned
get denendi : bulunamadi + status 0xa702
move denendi : bulunamadi + association failed
store denendi : kabul edildi + c-store succeeded [tag: InstitutionName]
store denendi : kabul edildi + c-store succeeded [tag: PatientName]
...
```

### Understanding Status Messages
* **`association failed`:** TCP connection failed, port is unreachable, timeout expired, or the remote node rejected the `Calling/Called AE Title` or requested *Presentation Context* during association negotiation.
* **`records returned` (`find`):** The server accepted the `C-FIND` query and returned matching study records (`0xFF00` / `0xFF01`).
* **`accepted (empty result)` (`find`):** The server permitted the `C-FIND` query, but no matching records were found (`0x0000`).
* **`c-get accepted` / `c-move accepted`:** The retrieval or routing request completed with pending/success DICOM status codes.
* **`c-store succeeded`:** The synthetic Secondary Capture DICOM object was accepted by the server with status `0x0000` (Success).
* **`status 0x....`:** An association was established, but the server rejected or failed the DIMSE operation with a specific hexadecimal DICOM status code.

---

## Default Tag List (`DEFAULT_TAGS`)

When `--loop-tags` is specified, `C-STORE` tests the following 10 DICOM attributes sequentially:

1. `InstitutionName`
2. `PatientName`
3. `StationName`
4. `ReferringPhysicianName`
5. `StudyDescription`
6. `SeriesDescription`
7. `OperatorName`
8. `PerformingPhysicianName`
9. `InstitutionalDepartmentName`
10. `AccessionNumber`

*(Note: By default, `PatientName` is initialized to `Test^Patient` while the selected tag receives the marker value; during `--loop-tags`, `PatientName` is overwritten with the marker on its turn.)*

---

## Operational Notes

> [!WARNING]
> **Synthetic Records on Target Systems:** If `C-STORE` is enabled on the target node, this script uploads synthetic `16x16` DICOM objects under `PatientName = Test^Patient` and `PatientID = 12345` (creating 10 separate studies/series when `--loop-tags` is used). Account for test data cleanup procedures before running against production PACS environments, and only test systems you are authorized to audit.
