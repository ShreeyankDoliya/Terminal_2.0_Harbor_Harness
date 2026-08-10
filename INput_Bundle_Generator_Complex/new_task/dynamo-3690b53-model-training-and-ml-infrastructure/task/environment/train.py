#!/usr/bin/env python3
import argparse, os, pickle, numpy as np
import mlp_core as M

def save_checkpoint(path, tr, accum, count):
    # STUB checkpoint: saves only the model weights. Resuming from this does NOT
    # reproduce an uninterrupted run bit-for-bit. Fix this so that resume is exact.
    with open(path,'wb') as f:
        pickle.dump({'W1':tr.W1,'b1':tr.b1,'W2':tr.W2,'b2':tr.b2}, f)

def load_checkpoint(path):
    with open(path,'rb') as f: d=pickle.load(f)
    tr=M.Trainer(); tr.W1=d['W1']; tr.b1=d['b1']; tr.W2=d['W2']; tr.b2=d['b2']
    return tr, None, 0

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--mode',required=True,choices=['full','save','resume'])
    ap.add_argument('--data',default='/app/data')
    ap.add_argument('--ckpt',default='/tmp/ckpt.pkl')
    ap.add_argument('--out',default='/app/final.npy')
    a=ap.parse_args()
    M.reset_rng()
    p1=os.path.join(a.data,'batches_phase1.npz'); p2=os.path.join(a.data,'batches_phase2.npz')
    if a.mode=='full':
        b=M.load_batches(p1)+M.load_batches(p2); tr=M.Trainer(); M.train_range(tr,b)
        np.save(a.out, M.weights_vector(tr))
    elif a.mode=='save':
        b=M.load_batches(p1); tr=M.Trainer(); acc,cnt=M.train_range(tr,b)
        save_checkpoint(a.ckpt,tr,acc,cnt)
    elif a.mode=='resume':
        b=M.load_batches(p2); tr,acc,cnt=load_checkpoint(a.ckpt)
        M.train_range(tr,b,acc,cnt)
        np.save(a.out, M.weights_vector(tr))

if __name__=='__main__': main()
