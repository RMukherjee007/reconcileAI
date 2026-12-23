-- A separate commit stream pins all evidence, including late cross-case attestations.
CREATE TABLE investigation.content_blob (
 hash bytea PRIMARY KEY,
 body bytea NOT NULL CHECK (octet_length(body)<=8000000 AND sha256(body)=hash)
);
CREATE TABLE investigation.evidence_head (
 singleton boolean PRIMARY KEY CHECK (singleton), last_seq bigint NOT NULL
);
INSERT INTO investigation.evidence_head VALUES(true,0);
CREATE TABLE investigation.artifact (
 case_id text NOT NULL, ref text NOT NULL, version int NOT NULL CHECK(version>0),
 seq bigint UNIQUE NOT NULL, recorded timestamptz NOT NULL,
 hash bytea NOT NULL REFERENCES investigation.content_blob,
 attributes jsonb NOT NULL, links jsonb NOT NULL, invoice_key text,
 withdrawn boolean NOT NULL,
 PRIMARY KEY(case_id,ref,version)
);
CREATE INDEX evidence_time ON investigation.artifact(case_id,recorded,seq);
CREATE INDEX verified_invoice ON investigation.artifact(invoice_key) WHERE invoice_key IS NOT NULL;

CREATE FUNCTION investigation.submit_artifact(meta jsonb, raw bytea, approved jsonb, verified_key text)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE
 c text:=meta->>'case';
 r text:=meta->>'ref';
 v int:=(meta->>'version')::int;
 t timestamptz:=(meta->>'recorded')::timestamptz;
 removed boolean:=(meta->>'withdrawn')::boolean;
 position bigint;
 prior investigation.artifact;
BEGIN
 PERFORM 1 FROM investigation.evidence_head FOR UPDATE;
 SELECT * INTO prior FROM investigation.artifact WHERE case_id=c AND ref=r ORDER BY version DESC LIMIT 1;
 IF v=prior.version AND prior.attributes=meta AND prior.hash=sha256(raw)
    AND prior.links=approved AND prior.invoice_key IS NOT DISTINCT FROM verified_key THEN
     RETURN prior.seq;
 END IF;
 IF v<>coalesce(prior.version,0)+1 OR t<prior.recorded OR
     (removed AND (octet_length(raw)>0 OR verified_key IS NOT NULL OR approved<>'[]'::jsonb)) THEN
     RAISE EXCEPTION 'Invalid artifact revision';
 END IF;
 UPDATE investigation.evidence_head SET last_seq=last_seq+1 RETURNING last_seq INTO position;
 INSERT INTO investigation.content_blob VALUES(sha256(raw),raw) ON CONFLICT DO NOTHING;
 INSERT INTO investigation.artifact VALUES(c,r,v,position,t,sha256(raw),meta,approved,verified_key,removed);
 RETURN position;
END $$;

-- Only current local citations can leave the aggregate. Restrictions and withdrawals
-- are live revocations, even on replay of a once-authorized historical snapshot.
CREATE FUNCTION investigation.evidence_feed(c text, t timestamptz, upper_mark bigint)
RETURNS TABLE(allowed boolean, attributes jsonb, seq bigint, body bytea, links jsonb, reused boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 WITH scope AS (
   SELECT s.allow_overlap FROM investigation.case_scope s, investigation.evidence_head h
   WHERE s.actor=session_user AND s.case_id=c AND t<=s.cutoff AND upper_mark>=0
     AND upper_mark<=s.watermark AND upper_mark<=h.last_seq
     AND NOT EXISTS (SELECT FROM investigation.restriction WHERE case_id=c)
 ), eligible AS (
   SELECT DISTINCT ON (a.case_id,a.ref) a.* FROM investigation.artifact a
   WHERE a.recorded<=t AND a.seq<=upper_mark AND a.case_id=c
   ORDER BY a.case_id,a.ref,a.version DESC
 ), active AS (
   SELECT * FROM eligible e WHERE NOT e.withdrawn AND NOT EXISTS
   (SELECT FROM investigation.artifact w WHERE w.case_id=c AND w.ref=e.ref
      AND w.version>e.version AND w.withdrawn)
 )
 SELECT s.allow_overlap,a.attributes,a.seq,b.body,a.links,
 s.allow_overlap AND a.invoice_key IS NOT NULL AND EXISTS (
   SELECT FROM investigation.artifact f WHERE f.case_id<>c AND f.invoice_key=a.invoice_key
   AND f.recorded<=t AND f.seq<=upper_mark AND NOT f.withdrawn
   AND NOT EXISTS(SELECT FROM investigation.restriction WHERE case_id=f.case_id)
   AND NOT EXISTS(SELECT FROM investigation.artifact newer WHERE newer.case_id=f.case_id
      AND newer.ref=f.ref AND newer.version>f.version
      AND (newer.withdrawn OR (newer.seq<=upper_mark AND newer.recorded<=t)))
 )
 FROM scope s LEFT JOIN active a ON true LEFT JOIN investigation.content_blob b USING(hash)
 ORDER BY a.seq
$$;
REVOKE ALL ON FUNCTION investigation.submit_artifact(jsonb,bytea,jsonb,text),
 investigation.evidence_feed(text,timestamptz,bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION investigation.submit_artifact(jsonb,bytea,jsonb,text) TO rai_ingest;
GRANT EXECUTE ON FUNCTION investigation.evidence_feed(text,timestamptz,bigint) TO rai_runtime,rai_reviewer;
