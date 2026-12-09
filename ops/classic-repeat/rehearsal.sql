CREATE TABLE IF NOT EXISTS bob_classic_rehearsal_v1(
  run TEXT NOT NULL CHECK(run LIKE 'synthetic-%'),
  step INTEGER NOT NULL CHECK(step BETWEEN 0 AND 2),
  parent TEXT NOT NULL CHECK(length(parent)=64),
  digest TEXT NOT NULL CHECK(length(digest)=64),
  gz_base64 TEXT NOT NULL CHECK(length(gz_base64) BETWEEN 1 AND 100000),
  PRIMARY KEY(run,step)
);
CREATE TRIGGER IF NOT EXISTS bob_classic_rehearsal_predecessor_v1
BEFORE INSERT ON bob_classic_rehearsal_v1
WHEN (NEW.step=0 AND NEW.parent!=printf('%064d',0)) OR
     (NEW.step>0 AND NOT EXISTS(SELECT 1 FROM bob_classic_rehearsal_v1
       WHERE run=NEW.run AND step=NEW.step-1 AND digest=NEW.parent))
BEGIN SELECT RAISE(ABORT,'rehearsal predecessor mismatch'); END;
CREATE TRIGGER IF NOT EXISTS bob_classic_rehearsal_conflict_v1
BEFORE INSERT ON bob_classic_rehearsal_v1
WHEN EXISTS(SELECT 1 FROM bob_classic_rehearsal_v1 WHERE run=NEW.run AND step=NEW.step
  AND (parent!=NEW.parent OR digest!=NEW.digest OR gz_base64!=NEW.gz_base64))
BEGIN SELECT RAISE(ABORT,'rehearsal event conflict'); END;
