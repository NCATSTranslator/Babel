# Sgroup types that mark a molfile as a polymer, as the molfile's "M  STY" lines name them: a structural repeat unit
# (SRU), a copolymer (COP), or a monomer of a polymer (MON). ChEBI draws polyphosphate as one phosphate inside an SRU
# bracket, colestipol as two MON brackets. InChI ignores Sgroups, so the SDF's InChI, InChIKey and PubChem Compound
# link for such a record describe the bracketed unit, not the polymer (issue #1394). Not every such record is a
# polymer: ChEBI also puts an SRU bracket round a drug's counter-ions when their number isn't specified, so which
# records lose their structure is decided by chemicals.find_unit_structure_chebis(). Every other Sgroup type in the
# ChEBI SDF (SUP, MUL, DAT, GEN, MOD) leaves the structure a single compound. The ChEBI SDF writes only V2000
# molfiles (2026-12-14); a V3000 molfile would declare Sgroups in "M  V30" blocks, which this doesn't read.
POLYMER_SGROUP_TYPES = frozenset({"SRU", "COP", "MON"})

# The key under which chebi_sdf_entry_to_dict() records a polymer Sgroup, when it is asked for. Not a tag: it is read
# from the molfile, and no normalized tag can contain "_sgroup" as ChEBI names them.
POLYMER_SGROUP_KEY = "molfile_polymer_sgroup"


def is_polymer_sgroup_line(line):
    """Whether a molfile line is an "M  STY" Sgroup-type line naming a type in POLYMER_SGROUP_TYPES.

    The line is ``M  STY  n  i1 t1  i2 t2 ...``: a count, then Sgroup index and type pairs.
    """
    return line.startswith("M  STY") and any(t in POLYMER_SGROUP_TYPES for t in line.split()[4::2])


def normalize_sdf_tag(tag_line):
    """
    Normalize an SDF data-item tag line ('> <ChEBI ID>') to the key used to look it up.

    This is the single definition of that normalization: lowercased, spaces stripped, underscores
    kept, with `formulae` folded onto `formula`. Anything that reasons about which tags a file
    carries -- notably docs/sources/CHEBI/sdf_tags/audit_sdf_tags.py -- must call this rather than
    re-implement it, or it ends up measuring different keys than the parser actually uses.

    :param tag_line: A raw SDF tag line, e.g. '> <ChEBI ID>'.
    :return: The normalized key, e.g. 'chebiid'.
    """
    key = tag_line.replace(">", "").replace("<", "").strip().replace(" ", "").lower()
    return "formula" if key == "formulae" else key


def read_sdf(infile, interesting_keys):
    """Given an sdf file name and a set of normalized tag keys (see normalize_sdf_tag()) that we'd
    like to extract, return a dictionary going chebiid -> {properties} where the properties are
    chosen from the interesting keys"""
    with open(infile) as inf:
        chebisdf = inf.read()
    lines = chebisdf.split("\n")
    chunk = []
    chebi_props = {}
    for line in lines:
        if "$$$$" in line:
            chebi_id, chebi_dict = chebi_sdf_entry_to_dict(chunk, interesting_keys=interesting_keys)
            chebi_props[chebi_id] = chebi_dict
            chunk = []
        else:
            if line != "\n":
                line = line.strip("\n")
                chunk += [line]
    return chebi_props


def chebi_sdf_entry_to_dict(sdf_chunk, interesting_keys=frozenset()):
    """
    Converts each SDF entry to a dictionary keyed by the normalized tag names in interesting_keys.

    If interesting_keys includes POLYMER_SGROUP_KEY, an entry whose molfile has a polymer Sgroup also gets that key,
    holding its polymer "M  STY" lines.
    """
    final_dict = {}
    current_key = "mol_file"
    chebi_id = ""
    for line in sdf_chunk:
        if len(line):
            if ">" == line[0]:
                current_key = normalize_sdf_tag(line)
                if current_key in interesting_keys:
                    final_dict[current_key] = []
                continue
            if current_key == "chebiid":
                chebi_id = line
            if current_key == "mol_file" and POLYMER_SGROUP_KEY in interesting_keys and is_polymer_sgroup_line(line):
                final_dict.setdefault(POLYMER_SGROUP_KEY, []).append(line)
            if current_key in interesting_keys:
                final_dict[current_key].append(line)
    return (chebi_id, final_dict)
