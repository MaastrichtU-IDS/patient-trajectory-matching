# Attribution for the extractor's data (E1b)

`lexicon.json` is a small derived subset (the cohort catalogue's concepts) of these releases. The releases themselves are
not in this repository; `tools/extraction/pins/*.json` pin each by sha256, version, source and licence.

- **HGNC** complete set (HUGO Gene Nomenclature Committee, https://www.genenames.org): gene symbols and names. CC0 1.0.
- **Orphadata** product 1, English, Dutch and French nomenclature: Orphadata: Free access data from Orphanet. (c) INSERM
  1999. Available on http://www.orphadata.com. Data version 2026-06-23. Creative Commons Attribution 4.0 International.
- **Mondo Disease Ontology** (Monarch Initiative), release 2026-11-03: labels and exact synonyms. Creative Commons
  Attribution 4.0 International.
- **Wikidata** (https://www.wikidata.org), a SPARQL snapshot of the labels and aliases of items carrying the catalogue's
  ATC codes, in English, Dutch and French. CC0 1.0.
- **The cohort's concept catalogue**: labels and coding displays (not ICD-10's or OMIM's), project data.
- **HPO**: not used. It is excluded until the project owner rules on its licence.

`medspacy/` holds rule files from **medspaCy 1.3.1** (https://github.com/medspacy/medspacy, MIT, (c) 2020 medspacy; the
licence text is `medspacy/LICENSE`): English ConText rules and section patterns, and Dutch ConText rules, which medspaCy
took from https://github.com/mi-erasmusmc/medspacy_dutch (MIT, (c) 2024 Erasmus MC Department of Medical Informatics),
described in https://www.medrxiv.org/content/10.1101/2024.03.14.24304289v1.full. The French rules in medspaCy come from
FastConText (Abdaoui et al. 2017) through a repository that declares no licence; they are not used.

`operational_additions.json` is what the project adds that is not lexical: ConText triggers and section headers, each with its
reason; the ruled extractor reads it. `informed_additions.json` holds the lexical terms (and two triggers), written after
the author saw the probe cohorts' gold surface forms; only the reported arm `extractor_plus_informed` reads it. Both are
disclosed in every report with their overlap with the gold surface forms.

## Licence texts, verbatim

### Dutch ConText rules: `LICENSE` of https://github.com/mi-erasmusmc/medspacy_dutch

The file `LICENSE` at the repository root, read from the GitHub contents API (`/repos/mi-erasmusmc/medspacy_dutch/contents/LICENSE`, raw media type) on 2026-11-30; the default branch's latest commit then was `2090231be91974b65ac7ec744a2494514999ff43` (2024-05-30). Its sha256 is `088844e82c4b2c8e8e2d29e7f18b40981c16412ce4d2750c032066ae261a5b89` (1,102 bytes). The rules we use are medspaCy 1.3.1's copy (`medspacy/nl_context_rules.json`), which names this repository as its source; we did not compare the two rule files.

```
MIT License

Copyright (c) 2024 Department of Medical Informatics, Erasmus MC

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### medspaCy: `LICENSE` of medspaCy 1.3.1

The file is `medspacy/LICENSE`, copied byte for byte from the PyPI source distribution `medspacy-1.3.1.tar.gz` (sha256 `976599d9446e98018b311951cfa926be5a59d0c140967b828fe98bc4bada40fe`):

```
MIT License

Copyright (c) 2020 medspacy

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
