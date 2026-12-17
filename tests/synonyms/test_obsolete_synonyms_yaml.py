"""What the shipped input_data/obsolete_synonyms.yaml removes, and what it must leave alone.

Every name here is one the 2026jul22 build gives a Disease or PhenotypicFeature clique (its
`Synonyms` Parquet export). The names to keep are the look-alikes each pattern was written around:
a substring match on "retard", "cretin", "dwarf" or "moon" takes all of them.
`uv run babel-synonym-filter-report` lists what the file removes from a whole build.
"""

import pytest

from src.categories import CHEMICAL_ENTITY, DISEASE, PHENOTYPIC_FEATURE
from src.synonyms.filter import SynonymFilter
from src.util import get_repo_root

pytestmark = pytest.mark.unit

DISEASE_TYPES = [DISEASE, "biolink:DiseaseOrPhenotypicFeature", "biolink:NamedThing"]
PHENOTYPE_TYPES = [PHENOTYPIC_FEATURE, "biolink:DiseaseOrPhenotypicFeature", "biolink:NamedThing"]

REMOVED = [
    # dwarfism
    "dwarfism, Levi type",
    "Pituitary dwarfism",
    "SNUB-NOSED TYPE OF DWARFISM",
    "Dwarf, asexual",
    "dwarfs pituitary",
    "brachydactylous dwarfs of mseleni",
    "Lorain; dwarfism",
    # Down syndrome's and the palpebral-fissure terms' synonyms
    "mongolism",
    "MONGOLOIDISM",
    "mongoloid slant",
    "Mongol slant",
    "antimongoloid slant of palpebral fissures",
    "anti-mongoloid tilt",
    # Mongolian spot
    "Mongolian spot",
    "Mongolian blue spot",
    "blue spot, mongolian",
    "mongolian macula",
    # moon face
    "Moon face",
    "moon facies",
    "'moon' face",
    "face moon shaped",
    # mental retardation
    "Mental Retardation",
    "MENTAL RETARDATION, X-LINKED 1",
    "mentally retarded",
    "retardation, mental",
    "retardation;mental",
    "retardation (mental)",
    "retardation, x-linked mental",
    "retarded mental development",
    "megalocornea-macrocephaly-mental and motor retardation syndrome",
    "mild mental retardat. iq 50-70",
]

KEPT = [
    "Down syndrome",
    "Nievergelt syndrome",
    "dwarf tapeworm infection",
    "infestation; tapeworm, dwarf",
    "epilepsy, mongolian gerbil",
    "Laurence-Moon syndrome",
    "moon molar teeth",
    "moon blindness",
    "red half-moon nail",
    "developmental retardation",
    "intrauterine growth retardation",
    "psychomotor retardation",
    "hearing loss-mental deficiency-growth retardation-clubbed digits-eeg abnormalities syndrome",
    "Retarded ejaculation",
    "secretin deficiency",
]


@pytest.fixture(scope="module")
def shipped_filter():
    return SynonymFilter(get_repo_root() / "input_data" / "obsolete_synonyms.yaml")


@pytest.mark.parametrize("name", REMOVED)
def test_outdated_name_is_removed(shipped_filter, name):
    """Should remove an outdated name from a disease and from a phenotype."""
    assert shipped_filter.removes(name, DISEASE_TYPES)
    assert shipped_filter.removes(name, PHENOTYPE_TYPES)


@pytest.mark.parametrize("name", KEPT)
def test_lookalike_name_is_kept(shipped_filter, name):
    """Should keep a current name that merely contains part of an outdated one."""
    assert shipped_filter.match(name, DISEASE_TYPES) is None
    assert shipped_filter.match(name, PHENOTYPE_TYPES) is None


@pytest.mark.parametrize("name", ["Mongolian spot", "dwarfism", "Mental Retardation"])
def test_entries_apply_only_to_diseases_and_phenotypes(shipped_filter, name):
    """Should leave another type's names alone: these words name organisms and chemicals too."""
    assert shipped_filter.match(name, [CHEMICAL_ENTITY, "biolink:NamedThing"]) is None


def test_every_entry_gives_its_reason_and_scope(shipped_filter):
    """Should give every entry a reason that cites a source, and a type scope, so a build log line and
    a report row explain themselves."""
    for entry in shipped_filter._entries:
        assert "http" in entry.reason or "#" in entry.reason, entry.term
        assert entry.only_for_types, entry.term
