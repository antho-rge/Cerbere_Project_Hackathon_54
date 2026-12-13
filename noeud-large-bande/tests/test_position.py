import pytest

from largebande.config import Config, charger
from largebande.position import PositionIllisible, lire_coordonnees, position_fixe
from largebande.protocole import valider


@pytest.mark.parametrize("texte", ["48.81019,7.83826", " 48.81019 , 7.83826 ", "48.81019 7.83826", "48.81019;7.83826"])
def test_coordonnees_acceptees(texte):
    assert lire_coordonnees(texte) == (48.81019, 7.83826)


@pytest.mark.parametrize("texte", ["48.81019", "48,81019, 7,83826", "nord, est", "95, 7", "48, 190"])
def test_coordonnees_refusees(texte):
    with pytest.raises(PositionIllisible):
        lire_coordonnees(texte)


def test_pose_d_un_poste_fixe():
    position = position_fixe("48.81019, 7.83826", 12.0, 450.0)
    message = valider(position.en_pose("n-toit", 1_797_000_000_000))
    assert message == {"type": "pose", "nodeId": "n-toit", "t": 1_797_000_000_000, "lat": 48.81019, "lon": 7.83826,
                       "altM": 12.0, "headingDeg": 90.0, "aimAzimuthDeg": 90.0}
    assert "altM" not in position_fixe("48.8, 7.8", None, None).en_pose("n-toit", 0)


def test_configuration_sans_position_ni_erreur():
    assert Config().position_fixe is None and position_fixe("  ", None, None) is None


def test_configuration_refuse_une_position_illisible():
    with pytest.raises(ValueError):
        charger(None, {"position": "quelque part"})
    assert charger(None, {"position": "48.81019,7.83826", "azimut_deg": 270.0}).position_fixe.azimut_deg == 270.0
