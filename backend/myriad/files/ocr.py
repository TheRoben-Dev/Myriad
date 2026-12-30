"""Text in images, read by macOS on this computer. Other systems have no reader yet."""

import sys


class NoReader(Exception):
    pass


def read_image(data: bytes) -> str:
    """The text line by line. Words on the same height are joined, so receipts keep their rows."""
    if sys.platform != "darwin":
        raise NoReader
    import Vision
    from Foundation import NSData

    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    request.setRecognitionLanguages_(["sv-SE", "en-US"])
    request.setUsesLanguageCorrection_(True)
    handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(
        NSData.dataWithBytes_length_(data, len(data)), None
    )
    done, error = handler.performRequests_error_([request], None)
    if not done:
        raise ValueError(str(error))
    rows: list[tuple[float, float, list[tuple[float, str]]]] = []
    for found in request.results() or []:
        box = found.boundingBox()
        middle, height = box.origin.y + box.size.height / 2, box.size.height
        text = found.topCandidates_(1)[0].string()
        for row in rows:
            if abs(row[0] - middle) < row[1] / 2:
                row[2].append((box.origin.x, text))
                break
        else:
            rows.append((middle, height, [(box.origin.x, text)]))
    rows.sort(key=lambda row: -row[0])  # the origin is at the bottom
    return "\n".join("  ".join(text for _, text in sorted(row[2])) for row in rows)
