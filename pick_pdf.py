#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 pdf_pending.txt 取前 N 个 code, 切成每批 BATCH 个, 输出 batches.json。"""
import json, sys

N = int(sys.argv[1]) if len(sys.argv) > 1 else 200
BATCH = int(sys.argv[2]) if len(sys.argv) > 2 else 40
OFFSET = int(sys.argv[3]) if len(sys.argv) > 3 else 0
codes = [l.strip() for l in open('pdf_pending.txt', encoding='utf-8') if l.strip()]
codes = codes[:N]
batches = [{'batch_no': OFFSET + i // BATCH, 'codes': codes[i:i+BATCH]}
           for i in range(0, len(codes), BATCH)]
print(json.dumps({'total': len(codes), 'batches': batches}))
