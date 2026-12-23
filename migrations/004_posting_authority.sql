-- Retain the existing function grants while upgrading previously provisioned ledgers.
CREATE OR REPLACE FUNCTION investigation.post_event(p jsonb, invalid text)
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
 IF p->>'kind' IN ('capture','authorization','capture_notice','settlement','refund','chargeback','fee','refund_reversal','capture_reversal','coverage')
    AND s NOT IN ('ledger','processor') THEN
   invalid := 'unauthorized_posting';
 END IF;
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
