CREATE TABLE lab_workspaces (owner TEXT PRIMARY KEY NOT NULL, created INTEGER NOT NULL, updated INTEGER, revision TEXT NOT NULL);
--> statement-breakpoint
CREATE VIEW my_workspaces AS SELECT * FROM lab_workspaces WHERE owner=(SELECT principal FROM account_scope WHERE singleton=1);
--> statement-breakpoint
CREATE TRIGGER scope_workspaces_INSERT BEFORE INSERT ON lab_workspaces WHEN NEW.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1) BEGIN SELECT RAISE(ABORT,'scope'); END;
--> statement-breakpoint
CREATE TRIGGER scope_workspaces_DELETE BEFORE DELETE ON lab_workspaces WHEN OLD.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1) BEGIN SELECT RAISE(ABORT,'scope'); END;
--> statement-breakpoint
CREATE TRIGGER scope_workspaces_UPDATE BEFORE UPDATE ON lab_workspaces WHEN OLD.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1) OR NEW.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1) BEGIN SELECT RAISE(ABORT,'scope'); END;
--> statement-breakpoint
CREATE TABLE lab_chunks (owner TEXT NOT NULL, revision TEXT NOT NULL, part INTEGER NOT NULL, payload BLOB NOT NULL, PRIMARY KEY(owner,part));
--> statement-breakpoint
CREATE VIEW my_chunks AS SELECT * FROM lab_chunks WHERE owner=(SELECT principal FROM account_scope WHERE singleton=1);
--> statement-breakpoint
CREATE TRIGGER scope_chunks_INSERT BEFORE INSERT ON lab_chunks WHEN NEW.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1) BEGIN SELECT RAISE(ABORT,'scope'); END;
--> statement-breakpoint
CREATE TRIGGER scope_chunks_DELETE BEFORE DELETE ON lab_chunks WHEN OLD.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1) BEGIN SELECT RAISE(ABORT,'scope'); END;
--> statement-breakpoint
CREATE TRIGGER scope_chunks_UPDATE BEFORE UPDATE ON lab_chunks WHEN OLD.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1) OR NEW.owner IS NOT (SELECT principal FROM account_scope WHERE singleton=1) BEGIN SELECT RAISE(ABORT,'scope'); END;
