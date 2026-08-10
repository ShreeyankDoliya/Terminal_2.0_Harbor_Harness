#!/usr/bin/env python3
import argparse, os, pickle, numpy as np
import mlp_core as M

def save_checkpoint(path, tr, accum, count):
    with open(path,'wb') as f:
        pickle.dump({'tr':vars(tr),'rng':M.get_rng_state(),'accum':accum,'count':count}, f)

def load_checkpoint(path):
    with open(path,'rb') as f: d=pickle.load(f)
    tr=M.Trainer()
    for k,v in d['tr'].items(): setattr(tr,k,v)
    M.set_rng_state(d['rng'])
    return tr, d['accum'], d['count']

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--mode',required=True,choices=['full','save','resume'])
    ap.add_argument('--data',default='/app/data'); ap.add_argument('--ckpt',default='/tmp/ckpt.pkl')
    ap.add_argument('--out',default='/app/final.npy')
    a=ap.parse_args(); M.reset_rng()
    p1=os.path.join(a.data,'batches_phase1.npz'); p2=os.path.join(a.data,'batches_phase2.npz')
    if a.mode=='full':
        b=M.load_batches(p1)+M.load_batches(p2); tr=M.Trainer(); M.train_range(tr,b); np.save(a.out,M.weights_vector(tr))
    elif a.mode=='save':
        b=M.load_batches(p1); tr=M.Trainer(); acc,cnt=M.train_range(tr,b); save_checkpoint(a.ckpt,tr,acc,cnt)
    elif a.mode=='resume':
        b=M.load_batches(p2); tr,acc,cnt=load_checkpoint(a.ckpt); M.train_range(tr,b,acc,cnt); np.save(a.out,M.weights_vector(tr))
if __name__=='__main__': main()
