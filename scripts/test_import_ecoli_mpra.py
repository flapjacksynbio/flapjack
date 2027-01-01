import unittest

import import_ecoli_mpra as mpra
from test_import_framework import MemoryAPI


class BulkAPI(MemoryAPI):
    def __init__(self):
        super().__init__()
        self.vectors = {}
        self.fail_after_write = False

    def rest(self, method, path, **params):
        assay = params["assay"]
        stored = self.rows.setdefault(assay, [])
        if (method, path) == ("GET", "bulk_export"):
            i = params["after"]
            end = i + min(self.page_size, params["limit"])
            return dict(results=stored[i:end], next_after=end if end < len(stored) else None)
        assert (method, path) == ("POST", "bulk_import")
        created = 0
        for row in params["rows"]:
            if "sequence" in row:
                vid = len(self.vectors) + 1
                self.vectors[vid] = row["vector_name"], row["sequence"]
                created += 1
            else:
                vid = row["vector_id"]
            stored.append(dict(row, assay_id=assay, vector_id=vid, vector_name=self.vectors[vid][0],
                               media_id=None, strain_ids=[], supplement_ids=[]))
        if self.fail_after_write:
            self.fail_after_write = False
            raise TimeoutError
        return dict(measurements_created=len(params["rows"]), samples_created=len(params["rows"]),
                    vectors_created=created)

    page_size = 1


class TestMPRA(unittest.TestCase):
    def setUp(self):
        self.api = BulkAPI()
        self.rows = mpra.parse(b"ACGT\t-1\tNA\tNA\tx\tinactive\n"
                               b"ACGT\t3\t1\t5\ty\tactive\n"
                               b"TTTT\t0\t2\t6\tx\tinactive\n")

    def run_upload(self):
        return mpra.upload(self.api, self.rows, mpra.vector_names(self.rows), 30, 1)

    def test_resume_and_reuse(self):
        self.api.fail_after_write = True
        with self.assertRaises(TimeoutError):
            self.run_upload()
        self.assertEqual(self.run_upload(), 2)
        self.assertEqual(self.run_upload(), 0)
        self.assertEqual(len(self.api.vectors), 2)
        results = {r["row"]: r for r in self.api.rows[1]}
        self.assertEqual(results[1]["vector_id"], results[2]["vector_id"])
        self.assertEqual([(results[i]["col"], results[i]["value"]) for i in (1, 2, 3)],
                         [(1, -1), (2, 3), (1, 0)])
        results[1]["value"] = 1
        with self.assertRaises(ValueError):
            self.run_upload()

    def test_invalid_input(self):
        for row in (b"", b"ACG\tnan\tNA\tNA\tx\tactive", b"ACG\t0\t1\tNA\tx\tinactive",
                    b"AX\t1\tNA\tNA\tx\tactive", b"AC\t1\tNA\tNA\tx\tunknown"):
            with self.assertRaises(ValueError):
                mpra.parse(row)


if __name__ == "__main__":
    unittest.main()
