import io
import zipfile

from app import legal


SAMPLE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<dokumente>
  <norm>
    <metadaten>
      <jurabk>GG</jurabk>
      <langue>Grundgesetz für die Bundesrepublik Deutschland</langue>
      <enbez>Art 1</enbez>
      <titel>Grundrechte</titel>
    </metadaten>
    <textdaten><text><Content><P>Die Würde des Menschen ist unantastbar.</P></Content></text></textdaten>
  </norm>
</dokumente>
"""


def test_unwrap_gii_zip_and_parse():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("gg.xml", SAMPLE_XML)
    raw = legal._unwrap_gii_payload(buf.getvalue())
    assert raw.decode().startswith("<?xml")
    law = legal.parse_gii_xml(raw.decode(), "GG", "gg")
    assert law["short"] == "GG"
    assert law["section_count"] == 1
    assert "Würde" in law["sections"][0]["text"]


def test_unwrap_gii_plain_xml_passthrough():
    assert legal._unwrap_gii_payload(SAMPLE_XML.encode()) == SAMPLE_XML.encode()


def test_unwrap_gii_empty_zip_raises():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("readme.txt", "kein xml")
    try:
        legal._unwrap_gii_payload(buf.getvalue())
    except legal.LegalError as exc:
        assert "XML" in str(exc)
    else:
        raise AssertionError("LegalError erwartet")
