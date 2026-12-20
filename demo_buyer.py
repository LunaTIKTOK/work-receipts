"""One-command, local-only walkthrough. Temporary files are discarded."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import threading
import time
from urllib.request import build_opener, ProxyHandler, Request

import buyer
import receipts
import trial

def main():
    print('Synthetic demo. No external network, accounts or payments.')
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        producer=d/'producer'
        trial.initialize(producer)
        invite=trial.issue(producer, 'synthetic-buyer')['token']
        source=d/'buyer-source.json'; pub=d/'buyer-signer.pem'
        source.write_bytes((producer/'source.json').read_bytes())
        pub.write_bytes((producer/'verifier.pub').read_bytes())
        with closing(buyer.open_db(d/'buyer.sqlite')) as ledger:
            pin=buyer.pin(ledger,producer/'job.json',source,pub,int(time.time())+120)
            stamp=ledger.execute('SELECT pinned_at FROM buyer_jobs').fetchone()[0]
            print('1. Buyer locked the test, source and signer before delivery.')
            time.sleep(max(0,stamp+1.035-time.time()))
            with trial.BoundServer(('127.0.0.1',0), trial.Handler) as srv:
                srv.state=producer; srv.reply_delay=0
                thread=threading.Thread(target=srv.serve_forever,daemon=True)
                thread.start()
                http=build_opener(ProxyHandler({}))
                try:
                    base=f'http://127.0.0.1:{srv.server_port}'
                    req=Request(base+'/v1/trial',
                        data=b'{"fixture":"correct","idempotency_key":"local_demo_1"}',
                        headers={'Authorization':'Bearer '+invite, 'Content-Type':'application/json'})
                    with http.open(req,timeout=5) as res:
                        envelope=json.load(res)['receipt']
                    artifact=d/'artifact.json'
                    with http.open(base+'/v1/artifact/correct',timeout=5) as res:
                        artifact.write_bytes(res.read())
                finally:
                    srv.shutdown();thread.join(timeout=2)
            receipt=d/'receipt.json';receipt.write_bytes(receipts.canon(envelope))
            wrong=d/'wrong.json'
            _, report=receipts.load(artifact)
            wrong.write_bytes(receipts.canon(dict(report,claimed_units=36)))
            try:
                buyer.accept(ledger,pin['job_id'],source,wrong,pub,receipt)
            except ValueError as ex:
                print('2. Rejected 36 units with the same source reference:',ex)
            else:
                raise RuntimeError('wrong artifact was accepted')
            result=buyer.accept(ledger,pin['job_id'],source,artifact,pub,receipt)
            replay=buyer.accept(ledger,pin['job_id'],source,artifact,pub,receipt)
            if not replay['replay'] or result['receipt_sha256']!=replay['receipt_sha256']:
                raise RuntimeError('unexpected replay result')
            print('3. Verified receipt and independently calculated',result['checks']['expected_units'],'units.')
            print('4. Replaying the receipt returned the same acceptance; no second acceptance.')
            print('Receipt SHA-256:',result['receipt_sha256'])

if __name__=='__main__':main()
