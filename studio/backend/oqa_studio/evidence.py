"""Expose captured case screenshots by opaque lazy-loaded Studio artifact IDs."""

import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from fastapi import HTTPException, Request
from starlette.responses import FileResponse


MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
MAX_IMAGE_BYTES = 16 * 1024 * 1024
_LIVE_RE = re.compile(r"live\.([A-Za-z0-9_-]{8,512})(\.[a-z]{3,4})\Z")


def _encode_live_id(oqa_session_id: str, case_id: str, step_index: int, image_index: int, suffix: str, attempt: int = 0) -> str:
    raw = json.dumps([oqa_session_id, case_id, step_index, image_index, attempt], separators=(",", ":")).encode("utf-8")
    token = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    return f"live.{token}{suffix}"


def _decode_live_id(artifact_id: str) -> tuple[str, str, int, int, int, str] | None:
    match = _LIVE_RE.fullmatch(artifact_id)
    if not match:
        return None
    token, suffix = match.group(1), match.group(2)
    if suffix not in MEDIA_TYPES:
        return None
    try:
        padded = token + "=" * (-len(token) % 4)
        decoded = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
        if (isinstance(decoded, list) and len(decoded) in (4, 5)
                and isinstance(decoded[0], str) and isinstance(decoded[1], str)
                and all(type(n) is int and n >= 0 for n in decoded[2:])):
            return decoded[0], decoded[1], decoded[2], decoded[3], decoded[4] if len(decoded) == 5 else -1, suffix
    except (ValueError, UnicodeDecodeError):
        return None
    return None


def _publish(source: Path, allowed: Path, destination: Path) -> str | None:
    """Fallback content-addressed publisher for legacy callers without an OQA session reference."""
    try:
        resolved = source.resolve(strict=True)
        suffix = resolved.suffix.lower()
        if not resolved.is_relative_to(allowed) or suffix not in MEDIA_TYPES or not resolved.is_file():
            return None
        with resolved.open("rb") as stream:
            content = stream.read(MAX_IMAGE_BYTES + 1)
        if not content or len(content) > MAX_IMAGE_BYTES:
            return None
        artifact_id = sha256(content).hexdigest() + suffix
        dest_key = destination.resolve()
        target = dest_key / artifact_id
        if not target.is_file():
            dest_key.mkdir(parents=True, exist_ok=True)
            temporary = dest_key / f".{uuid4().hex}.tmp"
            try:
                temporary.write_bytes(content)
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
        return artifact_id
    except (OSError, ValueError):
        return None


def _within_lexical(raw_path: str, allowed_prefix: str | None) -> bool:
    if not allowed_prefix:
        return True
    norm = os.path.normcase(os.path.abspath(raw_path))
    return norm.startswith(allowed_prefix)


def case_result(
    result: dict,
    allowed: Path | None,
    root: Path,
    *,
    oqa_session_id: str | None = None,
    case_id: str | None = None,
    attempt: int = 0,
) -> dict:
    public_steps = []
    destination = root / "evidence"
    use_lazy = bool(oqa_session_id and case_id)
    allowed_prefix = (
        os.path.normcase(os.path.abspath(str(allowed))).rstrip("\\/") + os.sep
        if allowed is not None
        else None
    )
    for step_idx, step in enumerate(result.get("steps") or []):
        public_step = {key: step[key] for key in ("n", "step", "title", "action", "status", "verdict", "expected", "actual", "reason")
                       if key in step}
        public_step.setdefault("n", step_idx + 1)
        expected = [point["text"] for point in step.get("point_status") or [] if point.get("text")]
        actual = [check["detail"] for check in step.get("checks") or [] if check.get("detail")]
        if expected:
            public_step.setdefault("expected", expected)
        if actual or step.get("reason"):
            public_step.setdefault("actual", actual or step["reason"])
        evidence = []
        for img_idx, image in enumerate(step.get("evidence") or []):
            raw_path = image.get("path") if isinstance(image, dict) else None
            if not isinstance(raw_path, str) or not raw_path:
                continue
            if use_lazy:
                suffix = Path(raw_path).suffix.lower()
                if suffix not in MEDIA_TYPES or not _within_lexical(raw_path, allowed_prefix):
                    continue
                artifact_id = _encode_live_id(oqa_session_id, case_id, step_idx, img_idx, suffix, attempt)
            else:
                if allowed is None:
                    continue
                artifact_id = _publish(Path(raw_path), allowed, destination)
            if artifact_id:
                phase = image.get("phase")
                entry = {"artifactId": artifact_id, "phase": phase}
                caption = image.get("caption")
                if isinstance(caption, str) and caption.strip():
                    entry["caption"] = caption.strip()[:160]
                evidence.append(entry)
                if phase in {"before", "after"}:
                    public_step.setdefault(f"{phase}ArtifactId", artifact_id)
        if evidence:
            public_step["evidence"] = evidence
            if not any(key in public_step for key in ("beforeArtifactId", "afterArtifactId")):
                public_step["artifactIds"] = [image["artifactId"] for image in evidence]
        public_steps.append(public_step)
    summary_keys = ("verdict", "error", "review_flags", "review", "triage", "elapsed", "duration",
                    "effects", "unexecuted", "reason", "run_id")
    return {key: result[key] for key in summary_keys if key in result} | {"steps": public_steps}


def _resolve_live_evidence(request: Request, artifact_id: str) -> tuple[Path, str] | None:
    parsed = _decode_live_id(artifact_id)
    if parsed is None:
        return None
    oqa_sid, case_id, step_idx, img_idx, attempt, suffix = parsed
    gateway = (
        getattr(getattr(request.app.state, "sessions", None), "gateway", None)
        or getattr(request.app.state, "oqa", None)
        or getattr(request.app.state, "gateway", None)
    )
    if gateway is None:
        return None
    try:
        allowed = gateway.evidence_root(oqa_sid).resolve()
        case = next((c for c in gateway.cases(oqa_sid) if c["id"] == case_id), None)
    except Exception:
        return None
    if not case:
        return None
    current = case.get("attempts") or 0
    # Legacy links cannot identify evidence after a rerun.
    if case.get("status") == "RUNNING" or (current > 1 if attempt == -1 else current != attempt):
        return None
    steps = (case.get("result") or {}).get("steps") or []
    if step_idx >= len(steps):
        return None
    images = (steps[step_idx] or {}).get("evidence") or []
    if img_idx >= len(images):
        return None
    raw_path = images[img_idx].get("path") if isinstance(images[img_idx], dict) else None
    if not isinstance(raw_path, str) or not raw_path:
        return None
    try:
        candidate = Path(raw_path).resolve(strict=True)
    except OSError:
        return None
    if candidate.suffix.lower() != suffix or not candidate.is_relative_to(allowed) or not candidate.is_file():
        return None
    return candidate, MEDIA_TYPES[suffix]


def get_evidence(request: Request, id: str) -> FileResponse:
    if id.startswith("live."):
        resolved = _resolve_live_evidence(request, id)
        if resolved is not None:
            candidate, media_type = resolved
            return FileResponse(
                candidate,
                media_type=media_type,
                headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=300"},
            )
        raise HTTPException(404, {"code": "ARTIFACT_NOT_FOUND", "message": "Evidence artifact was not found"})
    root = request.app.state.settings.artifact_root.resolve() / "evidence"
    media_type = MEDIA_TYPES.get(Path(id).suffix)
    if media_type and re.fullmatch(r"[0-9a-f]{64}\.[a-z]{3,4}", id):
        candidate = (root / id).resolve()
        if candidate.parent == root and candidate.is_file():
            return FileResponse(
                candidate,
                media_type=media_type,
                headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "public, max-age=31536000, immutable"},
            )
    raise HTTPException(404, {"code": "ARTIFACT_NOT_FOUND", "message": "Evidence artifact was not found"})
