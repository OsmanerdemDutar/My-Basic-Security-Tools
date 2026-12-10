import argparse
import numpy as np
from pydicom.dataset import Dataset, FileDataset, FileMetaDataset
from pydicom.uid import (
    ExplicitVRLittleEndian,
    ImplicitVRLittleEndian,
    PatientRootQueryRetrieveInformationModelFind,
    PatientRootQueryRetrieveInformationModelGet,
    PatientRootQueryRetrieveInformationModelMove,
    SecondaryCaptureImageStorage,
    generate_uid,
)
from pynetdicom import AE, StoragePresentationContexts

DEFAULT_TAGS = [
    "InstitutionName",
    "PatientName",
    "StationName",
    "ReferringPhysicianName",
    "StudyDescription",
    "SeriesDescription",
    "OperatorName",
    "PerformingPhysicianName",
    "InstitutionalDepartmentName",
    "AccessionNumber",
]


def build_dataset(tag: str, marker: str) -> FileDataset:
    """Create a minimal Secondary Capture dataset with a marker in the target tag."""
    meta = FileMetaDataset()
    meta.MediaStorageSOPClassUID = SecondaryCaptureImageStorage
    meta.MediaStorageSOPInstanceUID = generate_uid()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    meta.ImplementationClassUID = generate_uid()

    ds = FileDataset("probe.dcm", {}, file_meta=meta, preamble=b"\x00" * 128)
    ds.is_little_endian = True
    ds.is_implicit_VR = False

    ds.SOPClassUID = meta.MediaStorageSOPClassUID
    ds.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
    ds.StudyInstanceUID = generate_uid()
    ds.SeriesInstanceUID = generate_uid()
    ds.Modality = "OT"
    ds.PatientName = "Test^Patient"
    ds.PatientID = "12345"
    setattr(ds, tag, marker)

    # Small synthetic pixel buffer to satisfy Secondary Capture image attributes
    arr = np.zeros((16, 16), dtype=np.uint8)
    ds.Rows, ds.Columns = arr.shape
    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.BitsAllocated = 8
    ds.BitsStored = 8
    ds.HighBit = 7
    ds.PixelRepresentation = 0
    ds.PixelData = arr.tobytes()
    return ds


def try_find(host: str, port: int, called_ae: str, calling_ae: str, timeout: float) -> tuple[bool, str]:
    """Test DICOM C-FIND association and query response."""
    ae = AE(ae_title=calling_ae)
    ae.acse_timeout = timeout
    ae.dimse_timeout = timeout
    ae.network_timeout = timeout
    ae.add_requested_context(PatientRootQueryRetrieveInformationModelFind)

    assoc = ae.associate(host, port, ae_title=called_ae)
    if not assoc.is_established:
        return False, "association failed"

    try:
        query = Dataset()
        query.QueryRetrieveLevel = "STUDY"
        query.PatientID = "*"
        query.StudyInstanceUID = ""

        found = False
        for status, _ in assoc.send_c_find(query, PatientRootQueryRetrieveInformationModelFind):
            if not status:
                return False, "no status returned"
            if status.Status in (0xFF00, 0xFF01):
                found = True
            elif status.Status != 0x0000:
                return False, f"status {hex(status.Status)}"

        return True, "records returned" if found else "accepted (empty result)"
    finally:
        assoc.release()


def try_get(host: str, port: int, called_ae: str, calling_ae: str, timeout: float) -> tuple[bool, str]:
    """Test DICOM C-GET association and response status."""
    ae = AE(ae_title=calling_ae)
    ae.acse_timeout = timeout
    ae.dimse_timeout = timeout
    ae.network_timeout = timeout
    ae.requested_contexts = StoragePresentationContexts[:127]
    ae.add_requested_context(PatientRootQueryRetrieveInformationModelGet)

    assoc = ae.associate(host, port, ae_title=called_ae)
    if not assoc.is_established:
        return False, "association failed"

    try:
        query = Dataset()
        query.QueryRetrieveLevel = "STUDY"
        query.StudyInstanceUID = "*"

        statuses = [
            status.Status
            for status, _ in assoc.send_c_get(query, PatientRootQueryRetrieveInformationModelGet)
            if status
        ]
        if statuses and all(code in (0x0000, 0xFF00, 0xFF01) for code in statuses):
            return True, "c-get accepted"

        last_code = hex(statuses[-1]) if statuses else "no status"
        return False, f"status {last_code}"
    finally:
        assoc.release()


def try_move(
    host: str, port: int, called_ae: str, calling_ae: str, move_dest: str, timeout: float
) -> tuple[bool, str]:
    """Test DICOM C-MOVE association and response status."""
    ae = AE(ae_title=calling_ae)
    ae.acse_timeout = timeout
    ae.dimse_timeout = timeout
    ae.network_timeout = timeout
    ae.add_requested_context(PatientRootQueryRetrieveInformationModelMove)

    assoc = ae.associate(host, port, ae_title=called_ae)
    if not assoc.is_established:
        return False, "association failed"

    try:
        query = Dataset()
        query.QueryRetrieveLevel = "STUDY"
        query.StudyInstanceUID = "*"

        statuses = [
            status.Status
            for status, _ in assoc.send_c_move(query, move_dest, PatientRootQueryRetrieveInformationModelMove)
            if status
        ]
        if statuses and all(code in (0x0000, 0xFF00, 0xFF01) for code in statuses):
            return True, f"c-move accepted (dest: {move_dest})"

        last_code = hex(statuses[-1]) if statuses else "no status"
        return False, f"status {last_code}"
    finally:
        assoc.release()


def try_store(
    host: str, port: int, called_ae: str, calling_ae: str, ds: FileDataset, timeout: float
) -> tuple[bool, str]:
    """Test DICOM C-STORE association and transfer status."""
    ae = AE(ae_title=calling_ae)
    ae.acse_timeout = timeout
    ae.dimse_timeout = timeout
    ae.network_timeout = timeout
    ae.add_requested_context(
        SecondaryCaptureImageStorage,
        [ExplicitVRLittleEndian, ImplicitVRLittleEndian],
    )

    assoc = ae.associate(host, port, ae_title=called_ae)
    if not assoc.is_established:
        return False, "association failed"

    try:
        status = assoc.send_c_store(ds)
        if status and status.Status == 0x0000:
            return True, "c-store succeeded"
        code = hex(status.Status) if status else "no status"
        return False, f"status {code}"
    finally:
        assoc.release()


def safe_call(fn) -> tuple[bool, str]:
    """Execute a DIMSE probe function and catch unexpected exceptions."""
    try:
        return fn()
    except Exception as exc:
        return False, str(exc)


def run_query_ops(args: argparse.Namespace) -> list[tuple[str, bool, str]]:
    """Run tag-independent query/retrieve operations (FIND, GET, MOVE) once."""
    query_ops = [
        ("find", lambda: try_find(args.host, args.port, args.aec, args.aet, args.timeout)),
        ("get", lambda: try_get(args.host, args.port, args.aec, args.aet, args.timeout)),
        ("move", lambda: try_move(args.host, args.port, args.aec, args.aet, args.move_dest, args.timeout)),
    ]
    return [(name, *safe_call(fn)) for name, fn in query_ops]


def run_store_op(args: argparse.Namespace, tag: str, marker: str) -> tuple[str, bool, str]:
    """Build a dataset with a tag marker and run C-STORE once."""
    ds = build_dataset(tag, marker)
    ok, msg = safe_call(lambda: try_store(args.host, args.port, args.aec, args.aet, ds, args.timeout))
    return ("store", ok, msg)


def print_results(results: list[tuple[str, bool, str]], mode: str, tag_context: str | None = None) -> None:
    """Print operation results filtered by mode ('all', 'error', or 'accepted')."""
    suffix = f" [tag: {tag_context}]" if tag_context else ""
    for op_name, ok, msg in results:
        if mode == "error" and ok:
            continue
        if mode == "accepted" and not ok:
            continue
        status_label = "kabul edildi" if ok else "bulunamadi"
        print(f"{op_name} denendi : {status_label} + {msg}{suffix}")


def main() -> None:
    parser = argparse.ArgumentParser(description="DICOM FIND/GET/MOVE/STORE audit script")
    parser.add_argument("host", help="Target DICOM host or IP")
    parser.add_argument("-p", "--port", type=int, default=11112, help="Target DICOM port (default: 11112)")
    parser.add_argument("--aec", default="ORTHANC", help="Called AE Title (default: ORTHANC)")
    parser.add_argument("--aet", default="AUDIT_SCU", help="Calling AE Title (default: AUDIT_SCU)")
    parser.add_argument("--move-dest", default="STORESCP", help="C-MOVE destination AE Title (default: STORESCP)")
    parser.add_argument("--tag", default="InstitutionName", help="Target DICOM tag (default: InstitutionName)")
    parser.add_argument("--loop-tags", action="store_true", help="Iterate C-STORE over default DICOM tags once")
    parser.add_argument("--callback-url", default="", help="Optional marker prefix URL")
    parser.add_argument("--timeout", type=float, default=5.0, help="Network/DIMSE timeout in seconds")

    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("-e", "--error", action="store_true", help="Show only failed or rejected operations")
    mode_group.add_argument("-a", "--accepted", action="store_true", help="Show only accepted operations")

    args = parser.parse_args()
    mode = "error" if args.error else ("accepted" if args.accepted else "all")

    # Run FIND, GET, and MOVE once since they do not depend on the tag payload
    print_results(run_query_ops(args), mode)

    # Run C-STORE once for a single tag or across all default tags
    tags = DEFAULT_TAGS if args.loop_tags else [args.tag]
    for tag in tags:
        marker = f"{args.callback_url}/HIT_{tag}" if args.callback_url else f"AUDIT_{tag}"
        store_result = run_store_op(args, tag, marker)
        tag_label = tag if args.loop_tags else None
        print_results([store_result], mode, tag_context=tag_label)


if __name__ == "__main__":
    main()