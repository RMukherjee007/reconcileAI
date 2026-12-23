-- One producer sequence per synthetic case. The counter lock lasts until commit.
CREATE TABLE investigation.ledger_head (
 case_id text PRIMARY KEY, last_seq bigint NOT NULL
);
CREATE TABLE investigation.receipt (
 case_id text NOT NULL, seq bigint NOT NULL, arrived timestamptz NOT NULL DEFAULT clock_timestamp(),
 recorded timestamptz NOT NULL, processor text NOT NULL, account text NOT NULL,
 event_ref text NOT NULL, payload jsonb NOT NULL, outcome text NOT NULL, reason text,
 PRIMARY KEY (case_id,seq)
);
CREATE TABLE investigation.ledger_event (
 case_id text NOT NULL, seq bigint NOT NULL, processor text NOT NULL, account text NOT NULL,
 event_ref text NOT NULL, economic_key text NOT NULL, parent_key text, kind text NOT NULL,
 recorded timestamptz NOT NULL, payload jsonb NOT NULL,
 PRIMARY KEY(case_id,seq),
 UNIQUE(case_id,processor,account,event_ref),
 FOREIGN KEY(case_id,seq) REFERENCES investigation.receipt
);
CREATE INDEX ledger_history ON investigation.ledger_event(case_id,recorded,seq);
CREATE INDEX ledger_links ON investigation.ledger_event(case_id,parent_key);
CREATE TABLE investigation.allocation (
 case_id text NOT NULL, seq bigint NOT NULL, line text NOT NULL, amount bigint NOT NULL CHECK(amount>=0),
 quantity integer NOT NULL CHECK(quantity>0), PRIMARY KEY(case_id,seq,line),
 FOREIGN KEY(case_id,seq) REFERENCES investigation.ledger_event
);
CREATE TABLE investigation.dispute_line (
 case_id text NOT NULL, seq bigint NOT NULL, dispute text NOT NULL, line text NOT NULL,
 payment text, PRIMARY KEY(case_id,seq), FOREIGN KEY(case_id,seq) REFERENCES investigation.ledger_event
);
CREATE TABLE investigation.correction (
 case_id text NOT NULL, seq bigint NOT NULL, prior_ref text NOT NULL, withdrawn boolean NOT NULL,
 PRIMARY KEY(case_id,seq), FOREIGN KEY(case_id,seq) REFERENCES investigation.ledger_event
);
CREATE TABLE investigation.projection_job (
 case_id text NOT NULL, seq bigint NOT NULL, target text NOT NULL, applied timestamptz,
 PRIMARY KEY(case_id,seq,target), FOREIGN KEY(case_id,seq) REFERENCES investigation.ledger_event
);
CREATE TABLE investigation.projected_ref (
 case_id text NOT NULL, seq bigint NOT NULL, target text NOT NULL,
 PRIMARY KEY(case_id,seq,target), FOREIGN KEY(case_id,seq,target) REFERENCES investigation.projection_job
);
CREATE TABLE investigation.snapshot (
 actor name NOT NULL, case_id text NOT NULL, run_id text NOT NULL, cutoff timestamptz NOT NULL,
 mark bigint NOT NULL, overlap boolean NOT NULL, zone text NOT NULL,
 PRIMARY KEY(actor,case_id,run_id)
);

CREATE FUNCTION investigation.post_event(p jsonb, invalid text)
RETURNS TABLE(mark bigint, status text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
 c text := p->>'case_id';
 s text := p->>'source';
 a text := p->>'account';
 r text := p->>'ref';
 t timestamptz := (p->>'recorded')::timestamptz;
 existing jsonb;
BEGIN
 INSERT INTO investigation.ledger_head VALUES(c,1)
 ON CONFLICT(case_id) DO UPDATE SET last_seq=investigation.ledger_head.last_seq+1
 RETURNING last_seq INTO mark;
 SELECT payload INTO existing FROM investigation.ledger_event
 WHERE case_id=c AND processor=s AND account=a AND event_ref=r;
 status := CASE WHEN existing=p THEN 'duplicate' WHEN existing IS NOT NULL THEN 'collision'
                WHEN invalid IS NOT NULL THEN 'rejected' ELSE 'accepted' END;
 INSERT INTO investigation.receipt(case_id,seq,recorded,processor,account,event_ref,payload,outcome,reason)
 VALUES(c,mark,t,s,a,r,p,status,CASE WHEN status='collision' THEN 'event_key_collision' ELSE invalid END);
 IF status='accepted' THEN
   INSERT INTO investigation.ledger_event VALUES(c,mark,s,a,r,p->>'key',p->>'parent',p->>'kind',t,p);
   INSERT INTO investigation.allocation
   SELECT c,mark,x->>'line',(x->>'amount')::bigint,(x->>'quantity')::int
   FROM jsonb_array_elements(p->'parts') x;
   IF p->>'line' <> '' AND jsonb_array_length(p->'parts')=0 AND (p->>'amount')::bigint>0 THEN
      INSERT INTO investigation.allocation VALUES(c,mark,p->>'line',(p->>'amount')::bigint,(p->>'quantity')::int);
   END IF;
   IF p->>'kind'='dispute' THEN
      INSERT INTO investigation.dispute_line VALUES(c,mark,p->>'key',p->>'line',p->>'parent');
   END IF;
   IF p->>'previous' IS NOT NULL THEN
      INSERT INTO investigation.correction VALUES(c,mark,p->>'previous',(p->>'withdrawn')::boolean);
   END IF;
   INSERT INTO investigation.projection_job VALUES(c,mark,'case_timeline',NULL);
 END IF;
 RETURN NEXT;
END $$;

-- Persist an immutable snapshot handle, never a second unrestricted copy of the report.
CREATE FUNCTION investigation.pin_ledger(c text, run text, t timestamptz, zone_name text)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE chosen bigint; allowed boolean;
BEGIN
 SELECT max(r.seq),s.allow_overlap INTO chosen,allowed
 FROM investigation.case_scope s JOIN investigation.receipt r USING(case_id)
 WHERE s.actor=session_user AND s.case_id=c AND t<=s.cutoff
 AND r.seq<=s.watermark AND r.recorded<=t
 AND (r.payload->>'kind'<>'relationship' OR s.allow_overlap)
 AND NOT EXISTS(SELECT 1 FROM investigation.restriction WHERE case_id=c)
 GROUP BY s.allow_overlap;
 IF chosen IS NULL THEN RAISE insufficient_privilege; END IF;
 INSERT INTO investigation.snapshot VALUES(session_user,c,run,t,chosen,allowed,zone_name)
 ON CONFLICT DO NOTHING;
 SELECT mark INTO chosen FROM investigation.snapshot WHERE actor=session_user
 AND case_id=c AND run_id=run AND cutoff=t AND zone=zone_name;
 IF chosen IS NULL THEN RAISE EXCEPTION 'snapshot key conflict'; END IF;
 RETURN chosen;
END $$;

CREATE FUNCTION investigation.ledger_feed(c text, run text)
RETURNS TABLE(seq bigint, body jsonb, until_time timestamptz, watermark bigint, zone_name text,
              receipt_status text, reason_code text, scoped_ref text[])
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT r.seq,CASE WHEN (r.payload->>'trusted_recording')::boolean THEN e.payload END,
 p.cutoff,p.mark,p.zone,
 CASE WHEN (r.payload->>'trusted_recording')::boolean THEN r.outcome ELSE 'untrusted' END,
 r.reason, CASE WHEN (r.payload->>'trusted_recording')::boolean
                THEN ARRAY[r.processor,r.account,r.event_ref] END
 FROM investigation.snapshot p JOIN investigation.case_scope s USING(case_id,actor)
 JOIN investigation.receipt r USING(case_id)
 LEFT JOIN investigation.ledger_event e ON (e.case_id,e.seq)=(r.case_id,r.seq)
 WHERE p.actor=session_user AND p.case_id=c AND p.run_id=run
 AND p.cutoff<=s.cutoff AND p.mark<=s.watermark AND r.seq<=p.mark AND r.recorded<=p.cutoff
 AND (r.payload->>'kind'<>'relationship' OR (s.allow_overlap AND p.overlap))
 AND NOT EXISTS (SELECT 1 FROM investigation.restriction WHERE case_id=c)
 ORDER BY r.seq
$$;

-- Index only approved event references. Readers always reconstruct the permitted history.
CREATE FUNCTION investigation.project_batch(batch_size integer)
RETURNS bigint LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 WITH batch AS (
 SELECT case_id,seq,target FROM investigation.projection_job j WHERE applied IS NULL
 AND NOT EXISTS (SELECT 1 FROM investigation.restriction r WHERE j.case_id=r.case_id)
 ORDER BY case_id,seq LIMIT greatest(0,least(batch_size,1000)) FOR UPDATE SKIP LOCKED
 ), projected AS (
 INSERT INTO investigation.projected_ref SELECT * FROM batch ON CONFLICT DO NOTHING
 ), done AS (
 UPDATE investigation.projection_job j SET applied=clock_timestamp() FROM batch b
 WHERE (j.case_id,j.seq,j.target)=(b.case_id,b.seq,b.target) RETURNING j.seq
 ) SELECT count(*) FROM done
$$;
REVOKE ALL ON FUNCTION investigation.post_event(jsonb,text), investigation.pin_ledger(text,text,timestamptz,text),
 investigation.ledger_feed(text,text), investigation.project_batch(integer) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION investigation.post_event(jsonb,text), investigation.project_batch(integer) TO rai_ingest;
GRANT EXECUTE ON FUNCTION investigation.pin_ledger(text,text,timestamptz,text),
 investigation.ledger_feed(text,text) TO rai_runtime,rai_reviewer;
