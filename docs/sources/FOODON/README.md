# FoodOn and the food pipeline

[Issue #524](https://github.com/NCATSTranslator/Babel/issues/524)

The food pipeline (`src/createcompendia/food.py`, `src/snakefiles/food.snakefile`) writes
`Food.txt`, every clique typed `biolink:Food`. It has four identifier sources:

- **FoodOn**'s food classes (`src/datahandlers/foodon.py`): 14,779 classes.
- **FooDB**'s foods (`src/datahandlers/foodb.py`, [`FooDB/README.md`](../FooDB/README.md)): 992
  foods.
- **MeSH**'s J02 "Food and Beverages" descriptors, less some carve-outs: 104 descriptors (below).
- The **UMLS** CUIs food owns: those of its MeSH descriptors, and those whose only semantic type is
  T168 "Food" that no other pipeline holds. 8,805 CUIs against UMLS 2026AA.

UMLS links each food CUI to its MeSH descriptor. Otherwise none of the sources publishes a mapping
to another: FoodOn's cross-references point at LanguaL, SIREN, ITIS and the like, none of which
Babel ingests, and FooDB foods carry only NCBI Taxon, ITIS and Wikipedia ids. So FoodOn and FooDB
join the others only through mappings curated by hand in
[ArtisanalConcords](https://github.com/RobokopU24/ArtisanalConcords)
([#1302](https://github.com/NCATSTranslator/Babel/issues/1302)), each release pinned to a git tag:

- `FOODON_UMLS`: FoodOn → UMLS, 1,473 exact matches.
- `FOODB_FOODON`: FooDB → FoodOn, 1,121 exact matches.

The rules and decisions behind each curation are in each one's README in that repository
(`concords/food/foodon-umls/README.md`, `concords/food/foodb-foodon/README.md`).

## Which FoodOn classes

`config.yaml: food.foodon_roots` names FoodOn's two food branches,
[`FOODON:00001002`](http://purl.obolibrary.org/obo/FOODON_00001002) "food product" and
[`FOODON:00002403`](http://purl.obolibrary.org/obo/FOODON_00002403) "food material". The pipeline
takes FoodOn's own classes under either, less two groups:

- deprecated classes;
- mirrors of other agencies' product lists, whose labels end in "(efsa foodex2)" or "(gs1 gpc)".
  They restate another vocabulary's codes, and would sit beside FoodOn's own class for the same
  food as a second clique with nothing to join them. There are about 5,400 in release 2026-09-20.

Everything else in FoodOn is left out: the organisms it imports from NCBITaxon
([`FOODON:00001155`](http://purl.obolibrary.org/obo/FOODON_00001155) "watermelon plant" is a
subclass of `NCBITaxon:3654`), plant and animal parts, processes, packaging. Those are not foods,
and would otherwise compete with the taxon and anatomy pipelines for a name.

This is the same selection the ArtisanalConcords curations were predicted from, so every FoodOn
class a release names is in the ids file. `food.build_compendia()` fails if one is not, since that
means the release and the pinned FoodOn have drifted apart.

FoodOn is pinned to release 2026-09-20, the one the curations were made against.
`config.yaml: food.foodon_owl_url` points at the commit that made it, since FoodOn's versioned PURL
redirects to a tag that does not exist. Move it together with the curations.

## MeSH Food and Beverages

MeSH's food tree is J02 "Food and Beverages" (146 descriptors in MeSH 2026, each also filed under
G07.203 "Diet, Food, and Nutrition"). Food owns J02 in the MeSH tree registry
(`src/datahandlers/mesh/tree_numbers.py`), and everything about it is decided by tree, never by
listing descriptors.

J02 files some things that are not foods. These subtrees are carved out, and their descriptors stay
with whatever other pipeline owns them, or none:

| Carved-out subtree | What it holds | Where it goes |
| --- | --- | --- |
| J02.500.428 Dietary Proteins | Milk, Meat, Plant Proteins and the like | Protein (D12.776) |
| J02.500.681 Nutrients | Vitamins, Provitamins, Micronutrients, Trace Elements | Chemicals, or no pipeline |
| J02.500.514 Food Ingredients | Additives, Preservatives, Flavoring and Sweetening Agents, Fat Substitutes, High Fructose Corn Syrup | Chemicals, or no pipeline |
| J02.500.362 Dietary Carbohydrates | Dietary Carbohydrates, Dietary Sugars | Chemicals (D09) |
| J02.500.400 Dietary Fiber | Dietary Fiber, Resistant Starch, Prebiotics | Chemicals (D09) |
| J02.750 Sustenance | Sustenance, Food Deserts | No pipeline |
| J02.500.590 Meals | Meals, Breakfast, Lunch, Snacks | No pipeline |

That leaves food 104 descriptors. MeSH files many of them in J02 *and* in another pipeline's tree,
and food takes those too (`takes_cross_listed`): every other pipeline excludes whatever food's
section selects. Against MeSH 2026 that moves:

- **From chemicals (20):** Butter, Ghee, Margarine, Dietary Fats, Dietary Fats, Unsaturated; Corn,
  Cottonseed, Olive, Safflower, Sesame and Soybean Oil; Coffee, Tea, Teas, Herbal, Kombucha Tea;
  Drinking Water, Carbonated Water; Chewing Gum, Nicotine Chewing Gum; Dietary Advanced Glycation
  End Products.
- **From anatomy (11):** Milk, Milk, Human, Buttermilk, Kefir, Koumiss, Whey (A12 Body Fluids); Egg
  Yolk (A16); Fruit, Nuts, Seeds, Edible Grain (A18 Plant Structures).
- **From taxon (5):** Vegetables, Poultry, Edible Insects, Edible Grain, Crops, Agricultural.

Their CUIs follow them, by the rule that a CUI follows its MeSH descriptor, and food's UMLS concord
links each to its descriptor. A carved-out descriptor that is also filed under a food subtree stays
out ("Meat Proteins" is under Meat as well as Dietary Proteins), because an `EXCLUDE` at any
position wins.

### Known issues

These follow from deciding by tree. Each could be special-cased by descriptor, which this pipeline
deliberately doesn't do.

- **MeSH files only some oils as foods.** Olive, Corn, Cottonseed, Safflower, Sesame and Soybean Oil
  are in J02, so they are food's. Peanut, Coconut, Palm, Sunflower and Linseed Oil are not, so they
  stay chemicals', along with their curated FoodOn matches' CUIs.
- **Olive oil and the other J02 oils are split across two pipelines.** RxNorm and DrugBank list the
  six oils as drug ingredients (sesame oil is a vehicle in injectables), and UMLS puts those atoms
  on the same CUI as the food. The MeSH descriptor and its CUI now go to food, but the RXCUI and
  DrugBank IDs are chemicals' and stay there, so "olive oil" is a `Food` clique (MeSH, UMLS) and a
  chemical clique (DrugBank, RXCUI) in Node Normalization. Keeping the oils in chemicals would leave
  FoodOn's own "olive oil" food class apart from them instead, and moving the RxNorm and DrugBank
  IDs to food would cut them out of drug–chemical conflation. High Fructose Corn Syrup and Molasses
  are RxNorm ingredients too; HFCS is carved out with Food Ingredients and stays chemical, Molasses
  is food.
- **Fruit, Nuts, Seeds and Milk exist in anatomy and in food.** MeSH files them as plant structures
  or body fluids as well as foods. The MeSH descriptor and its CUI become the food; anatomy keeps
  its own classes for the plant part or the fluid (UBERON, EMAPA and NCIt "milk" stay in anatomy).
  That is defensible, since not every anatomical fruit is a food, but a caller holding the MeSH ID
  and one holding UBERON milk now get different cliques.
- **Some cross-listed descriptors are only loosely foods.** Buttermilk, Kefir and Koumiss were
  anatomy only because MeSH files them under Milk in A12. Nicotine Chewing Gum, a `Drug` clique
  today, comes along under Chewing Gum. Crops, Agricultural and Animal Feed come with the grains
  under them, and Water Insecurity with Drinking Water.
- **Supplementary concept records are not ceded.** An SCR that chemicals takes because it is mapped
  to a cross-listed descriptor (one mapped to "Olive Oil") stays in chemicals.

## Which UMLS concepts

UMLS types 11,044 CUIs T168 "Food". Rule `umls_mesh_ownership` gives food the ones nothing else can
claim, in the same place it decides every other pipeline's CUIs
([`UMLS/CuiFollowsMesh.md`](../UMLS/CuiFollowsMesh.md#owning-by-semantic-type-the-food-pipeline)):

| T168 CUIs | Count | Where they go |
| --- | --- | --- |
| Owned by food through a J02 descriptor | 91 | Food |
| Owned by another MeSH-owning pipeline through their descriptor | 56 | That pipeline (mostly chemicals) |
| Also typed something another pipeline selects, and not owned | 38 | Where that type puts them (mostly chemicals, as T109 "Organic Chemical") |
| No English, unsuppressed atom | 2,158 | Nowhere (leftover UMLS skips them too) |
| The rest | 8,701 | Food, by semantic type |

Food's J02 descriptors bring 13 more CUIs that are not T168, so food owns 8,805 in all.

Before food owned any MeSH, in the 2026jul22 build, all but one of its T168-only CUIs were
leftover-UMLS singletons already typed `biolink:Food`, so they move from `umls.txt` to `Food.txt`.
The other is
[`UMLS:C5238172`](https://uts.nlm.nih.gov/uts/umls/concept/C5238172) "Cetotiamine" (NCI, T168
only), which leaves the
[`CHEBI:135691`](http://purl.obolibrary.org/obo/CHEBI_135691) "cetotiamine" SmallMolecule clique
and becomes a Food singleton.

The curated `FOODON_UMLS` release names 938 CUIs. 35 of them are not food's: 17 follow a MeSH
descriptor outside J02 to chemicals (mostly oils, such as "peanut oil" and "coconut oil"), 13 are
typed Organic Chemical as well as Food and have no J02 descriptor ("Vegetable Oils", "canola oil",
"corn starch"), and 5 follow their descriptor to taxon or protein ("Onions", "Garlic"). The food
build drops the 44 curated pairs that name them (`food.foreign_umls_drop_reason()`), so a CUI is
never in two compendia. Their FoodOn partners stay in `Food.txt` without the CUI.

## The DrugBank "foods" are not here

Up to 2026jul22, `Food.txt` was a chemical output holding 285 DrugBank cliques such as
[`DRUGBANK:DB10505`](https://go.drugbank.com/drugs/DB10505) "Banana". DrugBank's entries are
allergenic extracts ("Banana allergenic extract"), not foods, so the chemical pipeline now types
them `biolink:ComplexMolecularMixture`
([`DRUGBANK/food-and-extracts/README.md`](../DRUGBANK/food-and-extracts/README.md)) and no longer
writes `Food.txt`. `chemicals.build_compendia()` raises if it ever types a clique into a class with
no file in `config.yaml: chemical_outputs`, so it cannot overwrite the food pipeline's file.

## No restricted prefix

The food pipeline passes `unique_prefixes=()`: no prefix is limited to one identifier per clique.
Its only concords are curated exact matches, and the curator accepted one food matching several
terms on the other side where neither vocabulary has a better partner. "cheddar cheese food
product" and "cheddar cheese" both match UMLS "Cheddar cheese", and 476 of the 1,234 curated
cliques hold two or more FoodOn classes. A restriction would not make any of those matches better;
it would only pick a winner by row order
([`docs/AddingNewSources.md`](../../AddingNewSources.md), step 3).

Transitive merging can make a clique broader than any one match. In release `food-2026-12-15`, FooDB
[`foodb.food:FOOD00025`](http://foodb.ca/foods/FOOD00025) "Common beet" shared a clique with
[`FOODON:03315024`](http://purl.obolibrary.org/obo/FOODON_03315024) "beet sugar" through
[`UMLS:C3811919`](https://uts.nlm.nih.gov/uts/umls/concept/C3811919) "Sugar beet (substance)",
because each step had been accepted as an exact match. That was fixed in the curation (release
`food-2026-12-16`), which is where a wrong merge is fixed, not here. The largest cliques have seven
identifiers. A review of the 137 cliques with five or more found them mostly one food's forms
("apple", "apple (raw)", "apple food product"), with a few broader merges left as curated: FooDB
"Pepper" (*Capsicum annuum*) with "Pepper (Capsicum)" (the genus), and FooDB "Hamburger" (a
sandwich) with "ground beef patty".

## The build, measured

A local build of `snakemake food` (UMLS 2026AA, FoodOn 2026-09-20, the `food-2026-12-16` releases)
wrote 22,304 cliques and kept every identifier (14,779 FoodOn, 8,805 UMLS, 992 FooDB, 104 MeSH):

| Clique | Count |
| --- | --- |
| FoodOn only | 12,879 |
| UMLS only | 7,866 |
| FooDB only | 307 |
| FoodOn + UMLS | 504 |
| FoodOn + FooDB | 347 |
| FoodOn + UMLS + FooDB | 299 |
| MeSH + UMLS | 36 |
| FoodOn + MeSH + UMLS | 36 |
| FoodOn + MeSH + UMLS + FooDB | 30 |

21,052 cliques are singletons. The largest has nine identifiers: four FoodOn vegetable classes, two
MeSH descriptors ("Vegetables" and "Vegetable Products") and their three CUIs. The source-impact
reports ([`impact-report.md`](impact-report.md),
[`FooDB/impact-report.md`](../FooDB/impact-report.md)) were generated with `--no-detail-files`;
their detail CSVs (about 4 MB) can be regenerated with
`uv run source-impact-report --source FOODON --concord FOODON_UMLS --pipelines food`.

## Downloads

| Download | From | Notes |
| --- | --- | --- |
| `babel_downloads/FOODON/foodon.owl` | `config.yaml: food.foodon_owl_url` | Pinned commit |
| `babel_downloads/foodb.food/Food.csv` | `config.yaml: food.foodb_food_csv_url` | Mirrored on stars; see [`FooDB/README.md`](../FooDB/README.md) |
| `babel_downloads/ArtisanalConcords/*.sssom.tsv` | `config.yaml: food.artisanal_concords` | Pinned release tag |
