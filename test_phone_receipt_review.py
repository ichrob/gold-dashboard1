import unittest
from handset_list_worker import review_empty_reasons


class Review(unittest.TestCase):
    def setUp(self):
        self.row=dict(isin='sample',images=[1],complete=False,unverifiedFields=[])
        self.old=dict(version=1,products=[self.row])
    def review(self, **changes):
        return review_empty_reasons(self.old,dict(products=[dict(self.row,**changes)]))
    def test_only_reasons(self):
        result=self.review(unverifiedFields=['ko-conflict'])
        self.assertEqual(result['reasonReview'],'explained')
        self.assertEqual(result['products'],[dict(self.row,unverifiedFields=['ko-conflict'])])
        self.assertEqual(self.row['unverifiedFields'],[])
    def test_changed_identity_or_acceptance_cannot_replace_original(self):
        for change in [dict(complete=True),dict(images=[2]),dict(isin='other')]:
            result=self.review(unverifiedFields=['ratio'],**change)
            self.assertEqual(result['products'],[self.row])
            self.assertEqual(result['reasonReview'],'unresolved')
    def test_unknown_strings_and_empty_reread(self):
        for reasons in [[],['raw screen text'],[None],['strike','unexpected']]:
            self.assertEqual(self.review(unverifiedFields=reasons)['products'],[self.row])
        self.assertEqual(review_empty_reasons(self.old,dict(products=[]))['products'],[self.row])
