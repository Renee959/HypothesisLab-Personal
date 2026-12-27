CREATE TABLE account_scope (
 singleton INTEGER PRIMARY KEY CHECK(singleton=1),
 principal TEXT NOT NULL CHECK(length(principal)=64)
);
--> statement-breakpoint
CREATE TABLE lab_vaults (
 owner TEXT PRIMARY KEY NOT NULL,
 revision TEXT NOT NULL,
 ciphertext TEXT NOT NULL CHECK(length(ciphertext) BETWEEN 68 AND 1398104),
 updated INTEGER NOT NULL
);
--> statement-breakpoint
CREATE TABLE lab_limits (
 owner TEXT PRIMARY KEY NOT NULL,
 daily INTEGER NOT NULL CHECK (daily BETWEEN 0 AND 8),
 updated INTEGER NOT NULL
);
--> statement-breakpoint
CREATE TABLE lab_calls (
 owner TEXT NOT NULL,
 request_id TEXT NOT NULL,
 day TEXT NOT NULL,
 started INTEGER NOT NULL,
 dimension TEXT NOT NULL,
 model TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('pending','success','upstream','timeout','invalid_result','unavailable','disabled','quota')),
 charged INTEGER NOT NULL CHECK(charged IN (0,1)),
 elapsed INTEGER,
 input_tokens INTEGER,
 output_tokens INTEGER,
 PRIMARY KEY(owner, request_id)
);
--> statement-breakpoint
CREATE INDEX lab_user_usage ON lab_calls(owner,day,charged,started);
--> statement-breakpoint
CREATE INDEX lab_global_usage ON lab_calls(day,charged);
--> statement-breakpoint
CREATE VIEW site_daily AS SELECT day,count(*) AS n FROM lab_calls WHERE charged=1 GROUP BY day;
--> statement-breakpoint
CREATE VIEW my_vaults AS SELECT * FROM lab_vaults WHERE owner=(SELECT principal FROM account_scope WHERE singleton=1);
--> statement-breakpoint
CREATE TRIGGER require_vaults_insert BEFORE INSERT ON lab_vaults
 WHEN NEW.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1)
 BEGIN SELECT RAISE(ABORT, 'owner mismatch'); END;
--> statement-breakpoint
CREATE TRIGGER require_vaults_update BEFORE UPDATE ON lab_vaults
 WHEN OLD.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1) OR NEW.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1)
 BEGIN SELECT RAISE(ABORT, 'owner mismatch'); END;
--> statement-breakpoint
CREATE TRIGGER require_vaults_delete BEFORE DELETE ON lab_vaults
 WHEN OLD.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1)
 BEGIN SELECT RAISE(ABORT, 'owner mismatch'); END;
--> statement-breakpoint
CREATE VIEW my_limits AS SELECT * FROM lab_limits WHERE owner=(SELECT principal FROM account_scope WHERE singleton=1);
--> statement-breakpoint
CREATE TRIGGER require_limits_insert BEFORE INSERT ON lab_limits
 WHEN NEW.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1)
 BEGIN SELECT RAISE(ABORT, 'owner mismatch'); END;
--> statement-breakpoint
CREATE TRIGGER require_limits_update BEFORE UPDATE ON lab_limits
 WHEN OLD.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1) OR NEW.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1)
 BEGIN SELECT RAISE(ABORT, 'owner mismatch'); END;
--> statement-breakpoint
CREATE TRIGGER require_limits_delete BEFORE DELETE ON lab_limits
 WHEN OLD.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1)
 BEGIN SELECT RAISE(ABORT, 'owner mismatch'); END;
--> statement-breakpoint
CREATE VIEW my_calls AS SELECT * FROM lab_calls WHERE owner=(SELECT principal FROM account_scope WHERE singleton=1);
--> statement-breakpoint
CREATE TRIGGER require_calls_insert BEFORE INSERT ON lab_calls
 WHEN NEW.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1)
 BEGIN SELECT RAISE(ABORT, 'owner mismatch'); END;
--> statement-breakpoint
CREATE TRIGGER require_calls_update BEFORE UPDATE ON lab_calls
 WHEN OLD.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1) OR NEW.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1)
 BEGIN SELECT RAISE(ABORT, 'owner mismatch'); END;
--> statement-breakpoint
CREATE TRIGGER require_calls_delete BEFORE DELETE ON lab_calls
 WHEN OLD.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1)
 BEGIN SELECT RAISE(ABORT, 'owner mismatch'); END;
