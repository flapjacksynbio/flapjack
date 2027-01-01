# Public synthetic biology datasets for Flapjack

Start with **VI-HDS** for a real plate, **Varner P70** for cell-free kinetics and **GSE201068** for a replicated endpoint import. For breadth within a single publication, the **Voigt lab yeast Cello paper** covers parts through circuit dynamics.

These are import candidates. No study has been loaded. “Checked” means the source table was inspected directly. “Listed” means the repository or publisher lists files, but the internal layout still needs validation. Counts refer to the named files, not necessarily an entire publication. Check data licensing before making a study public.

## Kinetics, parts and devices

| Source | Evidence and scope | Flapjack fit |
|---|---|---|
| [Microsoft VI-HDS](https://github.com/microsoft/vi-hds/tree/main/data) · [proc140916.csv](https://github.com/microsoft/vi-hds/blob/main/data/proc140916.csv) | Checked. Four device labels, 24 wells each. EYFP, ECFP, mRFP1 and OD each have 100 time points. 38,400 populated values. | Best first plate. Keep both columns called Content distinct (device and condition). Read decimal hours from the second row. Preserve the physical wells. Verify concentration units before assigning supplements. |
| [BMSSlib experimental inputs](https://github.com/EngBioNUS/BMSSlib/tree/master/Examples/InputData) | Checked all three CSVs. Constitutive expression for four promoters at 25 times, arabinose induction at nine levels and 49 times, NOT gate at two input states and 73 times. | Three small assays. Convert minutes to hours. Keep fluorescence normalized by growth and its SD as separate signals. Preserve percentage labels, including the control. Check rounded SD headers against column order. Exclude simulated Results files. |
| [Varner lab P70 cell-free TX–TL](https://github.com/varnerlab/Biophysical-TXTL-Model-Code/blob/master/src/P70-deGFP-model/data/Data.csv) | Checked. Five time points in hours, mean and SD for mRNA (nM) and GFP (µM). | One summary sample, four signals, 20 values. No live strain or OD normalization. Verify experimental context from the associated study before publishing. |
| [Varner lab P28 cell-free TX–TL](https://github.com/varnerlab/Biophysical-TXTL-Model-Code/tree/master/src/P28-cIssrA-model/data) | Eight pooled CSVs listed. Checked deGFP-protein-pooled.csv, six time points with concentration and SD. | Keep D4 and other pooled files distinct pending clarification of overlap. Avoid counting them as independent replicates. |
| [Duncker et al., distributed sensing](https://github.com/ked46/multiplexed_sensing/tree/main/Data%20files) · [analysis and metadata](https://github.com/ked46/multiplexed_sensing#readme) | Listed. Dated mixed-culture and crosstalk workbooks with OD and fluorescence time courses. | Best consortium test. Reconstruct well labels from the authors’ metadata. Assign multiple strains to a single sample where appropriate. Check for overlapping exports by date and well. |

## Voigt lab and Cello

| Source | What is available | Import priority |
|---|---|---|
| [Genetic circuit design automation for yeast](https://www.nature.com/articles/s41564-020-0757-2) | Six XLSX files listed. Figures 2–3 cover promoters, terminators and insulators, 4 sensors, 5 NOT/NOR gates, 6 circuits and 7 dynamics. | Start with Fig. 7 for time courses and Fig. 4 for sensor responses. Separate measured points from predictions and fits. Check whether the same observations recur across panels. |
| [Cello NOR gate cytometry](https://github.com/CIDARLAB/cello/tree/develop/resources/data/nor_gates/cytometry) | Listed. Gate directories include numbered REU text files and transfer matrices. | Verify file semantics and condition keys. Use a documented distribution summary per condition. Retain original distributions externally. Event index is not elapsed time. |
| [Circuit RNA-seq and ribosome profiling, GSE152664](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE152664) | Listed. Processed XLS workbook with read counts, FPKM, ribosome density and proteome fraction. | Lower priority. Select circuit-specific features and preserve feature IDs and units. These quantities have different interpretations from reporter fluorescence. |

## MPRA and promoter libraries

| Source | Evidence and scope | Flapjack fit |
|---|---|---|
| [LTR18A enhancer MPRA, GSE201068](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE201068) | Checked both enrichment tables. HepG2 and K562 each have 5,937 unique element IDs and three populated RNA columns, 35,622 values total. | Best MPRA pilot. Use cell line and replicate to distinguish assays. Join by element ID, never file order. Preserve enrichment scores as published. |
| [Synthetic B-cell promoters, GSE232161](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE232161) | Checked SynBP_MPRA.csv.gz. 23,885 distinct sequences, three log2 promoter-strength columns. 35,255 of 71,655 positions were empty or marked missing. | Good test of incomplete replicates. Skip missing entries, preserve measured zeros and retain the log2 scale. Keep a stable ID-to-sequence lookup. |
| [Random Promoter DREAM Challenge, Zenodo v2](https://zenodo.org/records/10633252) | Listed. Yeast promoter expression. The 9.2 MB filtered test file includes MAUDE expression. The training table is 724.8 MB. The deposit also includes human MPRA and Drosophila STARR-seq archives. | Pilot the expression-labelled test table before scaling. Sequence-only files lack measurement values. Keep benchmark partitions identifiable and check original study provenance for the other archives. |

## Import conventions

Follow the [API guide](api/index.html.md) and [registry model](../flapjack_api/registry/models.py).

- Use a study per publication and an assay per plate or coherent experimental block. Confirm instrument and temperature from methods. The assay requires a numeric temperature, so flag missing metadata before loading.
- For non-plate tables use deterministic virtual coordinates and retain the mapping to source identifiers. Use actual endpoint hours when available. If elapsed time is unspecified, document time zero as an endpoint convention and exclude those assays from kinetic analyses.
- Use signal names and descriptions to retain units, normalization, transformation and statistic. A standard deviation is a summary, never another replicate. Keep the source DOI, file version, sheet and any exclusions with the import record.
- Reuse vector IDs across assays. Repeating a vector name alone can create a DNA and vector per new sample. Benchmark registry growth on a subset before importing millions of sequences.
- Validate with dry_run on POST /api/bulk_import/ in batches of at most 5,000 observations. Check uniqueness across batches on assay, row, column, signal and time. Compare exported counts and several well traces or endpoint values with the source before sharing.
