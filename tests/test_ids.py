import pytest

from rqa100 import ids


@pytest.mark.parametrize("url,expected", [
    # arXiv in all its forms
    ("https://arxiv.org/abs/2509.00496", {"arxiv": "2509.00496"}),
    ("https://arxiv.org/abs/2509.00496v2", {"arxiv": "2509.00496"}),
    ("https://arxiv.org/pdf/2509.00496v1", {"arxiv": "2509.00496"}),
    ("https://arxiv.org/pdf/2509.00496.pdf", {"arxiv": "2509.00496"}),
    ("https://arxiv.org/html/2509.00496v2", {"arxiv": "2509.00496"}),
    ("http://export.arxiv.org/abs/hep-th/9901001v3", {"arxiv": "hep-th/9901001"}),
    ("https://www.alphaxiv.org/abs/2509.00496", {"arxiv": "2509.00496"}),
    ("https://doi.org/10.48550/arxiv.2509.00496", {"arxiv": "2509.00496"}),
    ("https://doi.org/10.48550/arXiv.2411.14199", {"arxiv": "2411.14199"}),
    # DOIs
    ("https://doi.org/10.1162/tacl.a.732", {"doi": "10.1162/tacl.a.732"}),
    ("https://link.springer.com/article/10.1007/s00011-023-01722-2", {"doi": "10.1007/s00011-023-01722-2"}),
    ("https://onlinelibrary.wiley.com/doi/10.1002/aur.70360", {"doi": "10.1002/aur.70360"}),
    ("https://onlinelibrary.wiley.com/doi/full/10.1002/aur.70360", {"doi": "10.1002/aur.70360"}),
    ("https://www.tandfonline.com/doi/abs/10.1080/1234.2020.1111/", {"doi": "10.1080/1234.2020.1111"}),
    ("https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0304990", {"doi": "10.1371/journal.pone.0304990"}),
    ("https://journals.plos.org/plosone/article?id=10.1371%2Fjournal.pone.0304990", {"doi": "10.1371/journal.pone.0304990"}),
    ("https://www.frontiersin.org/journals/psychiatry/articles/10.3389/fpsyt.2020.596032/full", {"doi": "10.3389/fpsyt.2020.596032"}),
    ("https://www.biorxiv.org/content/10.1101/2024.05.11.593709v1.full", {"doi": "10.1101/2024.05.11.593709"}),
    ("https://www.nature.com/articles/s41590-025-02353-x", {"doi": "10.1038/s41590-025-02353-x"}),
    ("https://www.nature.com/articles/s43856-025-01300-z?code=ebf5&error=cookies_not_supported", {"doi": "10.1038/s43856-025-01300-z"}),
    ("https://idpjournal.biomedcentral.com/articles/10.1186/s40249-023-01086-z", {"doi": "10.1186/s40249-023-01086-z"}),
    ("https://dl.acm.org/doi/full/10.1145/3772318.3791843", {"doi": "10.1145/3772318.3791843"}),
    # PubMed / PMC
    ("https://pubmed.ncbi.nlm.nih.gov/41272382/", {"pmid": "41272382"}),
    ("https://pubmed.ncbi.nlm.nih.gov/PMC9866804", {"pmcid": "PMC9866804"}),
    ("https://pmc.ncbi.nlm.nih.gov/articles/PMC10123579/", {"pmcid": "PMC10123579"}),
    ("https://ncbi.nlm.nih.gov/pmc/articles/PMC10123579", {"pmcid": "PMC10123579"}),
    # no id
    ("https://www.healthcarebusinesstoday.com/beyond-the-virus-natural-paths-to-healing-long-covid/", {}),
    ("https://mdpi.com/immuno2030033", {}),
    ("https://www.biorxiv.org/content/biorxiv/early/2024/05/13/2024.05.11.593709.full.pdf", {}),
])
def test_ids_from_url(url, expected):
    assert ids.ids_from_url(url) == expected


def test_ids_from_url_multi_segment_dois():
    r = ids.ids_from_url("https://direct.mit.edu/tacl/article/doi/10.1162/TACL.a.732/137441/RESEARCHQA-Evaluating")
    assert r["doi_candidates"] == ["10.1162/tacl.a.732/137441/researchqa-evaluating", "10.1162/tacl.a.732/137441",
                                   "10.1162/tacl.a.732"]
    r = ids.ids_from_url("https://iopscience.iop.org/article/10.1149/1945-7111/ab9929")
    assert r["doi"] == "10.1149/1945-7111/ab9929" and r["doi_candidates"][-1] == "10.1149/1945-7111"
    r = ids.ids_from_url("https://onlinelibrary.wiley.com/doi/10.1155/2022/9047554")
    assert r["doi_candidates"] == ["10.1155/2022/9047554", "10.1155/2022"]
    r = ids.ids_from_url("https://onlinelibrary.wiley.com/doi/full/10.1155/2022/9047554")   # 'full' before the DOI
    assert r["doi"] == "10.1155/2022/9047554"


def test_ids_from_meta():
    meta = {"citation_doi": ["10.1101/2024.05.11.593709"], "citation_title": ["x"]}
    assert ids.ids_from_meta(meta) == {"doi": "10.1101/2024.05.11.593709"}
    assert ids.ids_from_meta({"citation_doi": ["doi:10.1016/J.CELL.2020.01.001"]}) == {"doi": "10.1016/j.cell.2020.01.001"}
    assert ids.ids_from_meta({"citation_arxiv_id": ["2509.00496v2"]}) == {"arxiv": "2509.00496"}
    assert ids.ids_from_meta({"dc.identifier": ["https://doi.org/10.48550/arXiv.2509.00496"]}) == {"arxiv": "2509.00496"}
    assert ids.ids_from_meta({}) == {}


def test_normalize_url():
    assert ids.normalize_url("https://www.Example.org/a/b/?x=1#frag") == "example.org/a/b?x=1"
