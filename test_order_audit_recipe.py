import subprocess
import sys
import unittest

class TestOrderAuditRecipe(unittest.TestCase):
    def test_independent_exact_recipe_validator(self):
        subprocess.run([sys.executable,"ops/ci/verify-order-audit-recipe.py","--self-test"],check=True)

if __name__=="__main__":
    unittest.main()
