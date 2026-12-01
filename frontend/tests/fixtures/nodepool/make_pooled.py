"""Python writer for the node-pool/1 recording format, used to make the cross-implementation test fixture.

heap {id: node} -> {id: pool_index}; the pool holds each distinct node once. The viewer has its own writer
(src/nodepool.ts); tests/nodepool.test.ts checks that a file written here reads back as the original recording.

Write the committed fixture again after re-recording the C++ examples (run from the frontend folder):
    python3 tests/fixtures/nodepool/make_pooled.py public/examples/cpp_10_writes_a_file.trace.json \
        tests/fixtures/nodepool/cpp_10_writes_a_file.python-pooled.json
Compare sizes of any recordings, without writing anything:
    python3 tests/fixtures/nodepool/make_pooled.py --measure some.trace.json other.trace.json
"""
import argparse, json, gzip, os
def canon(x): return json.dumps(x, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
def encode(trace):
    pool, index = [], {}          # index: exact canonical text -> position (dict equality = full text compare, no digest)
    events = []
    for e in trace['events']:
        e2 = dict(e)
        if 'heap' in e:
            links = {}
            for nid, node in e['heap'].items():
                k = canon(node)
                i = index.get(k)
                if i is None:
                    i = index[k] = len(pool); pool.append(node)
                links[nid] = i
            e2['heap'] = links
        events.append(e2)
    out = dict(trace); out['events'] = events
    out['encoding'] = 'node-pool/1'; out['node_pool'] = pool
    return out
def decode(enc):
    pool = enc['node_pool']
    out = {k: v for k, v in enc.items() if k not in ('encoding', 'node_pool')}
    ev = []
    for e in enc['events']:
        e2 = dict(e)
        if 'heap' in e: e2['heap'] = {nid: pool[i] for nid, i in e['heap'].items()}
        ev.append(e2)
    out['events'] = ev
    return out
def size(x): return len(json.dumps(x, separators=(',', ':')))
def gz(x): return len(gzip.compress(json.dumps(x, separators=(',', ':')).encode(), 6))
def measure(paths):
    for f in paths:
        try: t = json.load(open(f))
        except (OSError, ValueError) as exc:
            print(f"{f}: skipped ({exc})"); continue
        if not isinstance(t, dict) or not t.get('events'): continue
        enc = encode(t); dec = decode(json.loads(json.dumps(enc)))   # through real JSON round trip
        ok = canon(dec) == canon(t)
        full, pl = size(t), size(enc)
        print(f"{os.path.basename(f)[:34]:34} ev={len(t['events']):5} equal={ok} full={full/1e6:7.2f}MB pool={pl/1e6:6.2f}MB ({pl/full*100:5.1f}%) gz_full={gz(t)/1e6:5.2f} gz_pool={gz(enc)/1e6:5.2f} unique={len(enc['node_pool'])}", flush=True)
if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--measure', action='store_true', help='print sizes for each file instead of writing a fixture')
    parser.add_argument('paths', nargs='+', help='INPUT OUTPUT, or with --measure any number of recordings')
    args = parser.parse_args()
    if args.measure:
        measure(args.paths)
    elif len(args.paths) != 2:
        parser.error('give exactly an input recording and an output file (or use --measure)')
    else:
        enc = encode(json.load(open(args.paths[0], encoding='utf-8')))
        with open(args.paths[1], 'w', encoding='utf-8') as out:
            out.write(json.dumps(enc, separators=(',', ':')) + '\n')   # the same compact text as the committed fixture
        print(f"{args.paths[1]}: {len(enc['node_pool'])} distinct nodes")
