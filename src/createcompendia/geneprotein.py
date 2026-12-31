import logging
from collections import defaultdict

import jsonlines

from src.babel_utils import glom
from src.categories import GENE
from src.metadata.provenance import write_concord_metadata
from src.model.intermediates import read_concord_pairs, read_concords
from src.prefixes import NCBIGENE, UNIPROTKB
from src.util import LoggingUtil, Text

logger = LoggingUtil.init_logging(__name__, level=logging.ERROR)


def build_uniprotkb_ncbigene_relationships(infile, outfile, metadata_yaml):
    """Write a UniProtKB -> NCBIGene concord from the GeneID rows of UniProtKB's idmapping file.

    GeneProtein conflation models one gene with many proteins, but the mapping file can give a protein
    more than one gene. Such a protein is left out of the concord altogether, rather than linked to
    every gene, which would merge those genes and their proteins into one large conflation (#514).
    Picking the right gene instead would need a rule that isn't written yet (#1532 proposes HGNC's
    UniProt mappings for human genes). docs/Conflation.md ("GeneProtein") has the reasoning and an example.
    """
    mappings = defaultdict(list)
    with open(infile) as inf:
        for line in inf:
            x = line.strip().split()
            if x[1] == "GeneID":
                uniprot_id = f"{UNIPROTKB}:{x[0]}"
                ncbigene_id = f"{NCBIGENE}:{x[2]}"
                mappings[uniprot_id].append(ncbigene_id)
    with open(outfile, "w") as outf:
        for uniprot_id, ncbigene_ids in mappings.items():
            if len(ncbigene_ids) == 1:
                ncbigene_id = ncbigene_ids[0]
                outf.write(f"{uniprot_id}\trelated_to\t{ncbigene_id}\n")

    write_concord_metadata(
        metadata_yaml,
        name="build_uniprotkb_ncbigene_relationships()",
        description="Extract NCBIGene-UniProtKB relationships from UniProtKB id-mapping file {infile}",
        sources=[
            {
                "type": "UniProtKB",
                "name": "UniProtKB idmapping file",
                "filename": infile,
            }
        ],
        concord_filename=outfile,
    )


def merge(geneproteinlist):
    """We have a gene and one or more proteins.  We want to create a combined something."""
    geneprotein = {}
    # Use the gene's ID.
    # The gene should be first in the list by construction
    gene = geneproteinlist[0]
    geneprotein["id"] = gene["id"]
    geneprotein["equivalent_identifiers"] = gene["equivalent_identifiers"]
    for protein in geneproteinlist[1:]:
        # there shouldn't be any overlap here, so we can just concatenate
        geneprotein["equivalent_identifiers"] += protein["equivalent_identifiers"]
    # Now, we need to slightly modify the types. Not sure this is good, but maybe it is?
    geneprotein["type"] = [GENE] + protein["type"]
    return geneprotein


kl = {"NCBIGene": 0, "UniProtKB": 1}


def gpkey(curie):
    """There are only NCBIGene and UniProtKB.  I want all the NCBI first and UniProt second, and after that, lexically sorted"""
    pref = Text.get_prefix(curie)
    return (kl[pref], curie)


def collect_valid_ids(compendium_file, idset):
    with jsonlines.open(compendium_file, "r") as inf:
        for line in inf:
            ids = [x["i"] for x in line["identifiers"]]
            idset.update(ids)


def build_conflation(geneprotein_concord, gene_compendium, protein_compendium, outfile):
    """
    Fortunately our concord is in terms of the two preferred ids.
    All we should have to do is load that in, glom it up, and write out the groups
    But, there are some things in the concord that don't exist in at least the gene (maybe in the protein as well)
    """
    all_ids = set()
    collect_valid_ids(gene_compendium, all_ids)
    collect_valid_ids(protein_compendium, all_ids)
    conf = {}
    # Streamed straight into glom(), without holding the file's pairs: see read_concord_pairs().
    # all_ids is fixed before the concord is read, so filtering while glom() runs is safe.
    glom(
        conf,
        ((s, o) for s, o in read_concord_pairs(geneprotein_concord) if s in all_ids and o in all_ids),
        # Restricts nothing: the conflation merges gene and protein cliques by their preferred ids.
        # It used to inherit glom()'s old (INCHIKEY,) default, which none of those ids match (#882).
        unique_prefixes=(),
    )
    conf_sets = set([frozenset(x) for x in conf.values()])
    with jsonlines.open(outfile, "w") as outf:
        for cs in conf_sets:
            lc = list(cs)
            lc.sort(key=gpkey)
            outf.write(lc)


def build_compendium(gene_compendium, protein_compendium, geneprotein_concord, outfile):
    """Gene and Protein are both pretty big, and we want this to happen somewhat easily.
    Fortunately our concord is in terms of the two preferred ids.
    So first we load in that concord.
    Then we load in the genes.  If we don't have the gene in our concord, we immediately just dump it to the outfile
    Then we load in the proteins.  If we don't have the protein in our concord we immediately dump it to the outfile
    If we do have the protein, then we merge it with the gene version and dump that to the file.
    So at most, we only have the genes that map to proteins in memory at the same time.

    There is one complication- the gene/protein links are not 1:1.  There are multiple UniProts associated with
    the same gene.  So we need to read until we have all of the proteins for a gene before we merge/write.
    """
    uniprot2ncbi = {}
    ncbi2uniprot = defaultdict(list)
    for x in read_concords(geneprotein_concord):
        uniprot2ncbi[x[0]] = x[2]
        ncbi2uniprot[x[2]].append(x[0])
    mappable_gene_ids = set(uniprot2ncbi.values())
    mappable_genes = defaultdict(list)
    with jsonlines.open(outfile, "w") as outf:
        with jsonlines.open(gene_compendium, "r") as infile:
            for gene in infile:
                best_id = gene["id"]["identifier"]
                if best_id not in mappable_gene_ids:
                    outf.write(gene)
                else:
                    mappable_genes[best_id].append(gene)
        with jsonlines.open(protein_compendium, "r") as infile:
            for protein in infile:
                uniprot_id = protein["id"]["identifier"]
                if uniprot_id not in uniprot2ncbi:
                    outf.write(protein)
                else:
                    # Found a match!
                    try:
                        ncbi_id = uniprot2ncbi[uniprot_id]
                        mappable_genes[ncbi_id].append(protein)
                        if len(mappable_genes[ncbi_id]) == len(ncbi2uniprot[ncbi_id]) + 1:
                            newnode = merge(mappable_genes[ncbi_id])
                            outf.write(newnode)
                            # Remove once we've written so we can make sure to clean up at the end
                            del mappable_genes[ncbi_id]
                    except Exception:
                        # What can happen is that there is an NCBI that gets discontinued, but that information hasn't
                        # made its way into the gene/protein concord. So we might try to look up a gene record
                        # that no longer exists
                        outf.write(protein)
            # It can happen that there is a protein-gene link where the gene doesn't exist in our data.
            # Then we end up with proteins left over in mappable_genes that need to be written out.
            for missing_gene in mappable_genes:
                for protein in mappable_genes[missing_gene]:
                    outf.write(protein)
