import xml.etree.ElementTree as ET


def test_built_stages_go_out_as_kml(tmp_path):
    from acr_map_generator.export.kml import NS, write_stages_kml

    stages = [
        {
            "name": "SS1",
            "line": [[3.1, 44.8], [3.101, 44.801], [3.102, 44.8015]],
            "start": [3.1, 44.8],
            "finish": [3.1015, 44.8012],
            "stop": [3.102, 44.8015],
        }
    ]
    path = write_stages_kml(tmp_path / "out.kml", "La Fauge (built)", stages)
    root = ET.parse(path).getroot()
    k = f"{{{NS}}}"
    folder = root.find(f"{k}Document/{k}Folder")
    assert folder.find(f"{k}name").text == "SS1"
    names = [pm.find(f"{k}name").text for pm in folder.iter(f"{k}Placemark")]
    assert names == ["SS1", "start", "finish", "stop"]  # the line and the timing points, nothing else
    gen = root.find(f"{k}Document/{k}ExtendedData/{k}Data[@name='generator']/{k}value").text
    assert gen.startswith("ACR Map Generator")  # the file names the app that wrote it
    coords = folder.find(f"{k}Placemark/{k}LineString/{k}coordinates").text.split()
    assert len(coords) == 3 and coords[0] == "3.1000000,44.8000000"
