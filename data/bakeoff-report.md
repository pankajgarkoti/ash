# ash bake-off report (override 3, expanded corpus)

- pool=343496 train=274591 eval=68683 lowband(n, classical conf<0.95)=2133 probe=2000 (held-out command sessions, seed 7)
- p99 unit: ms/line on this machine, batch=1. Hard gate: p99 < 50.

| model | eval acc | eval FP | eval FN | low acc | low FP | probe FP | p50 | p99 | train |
|---|---|---|---|---|---|---|---|---|---|
| bert | 0.9397 | 0.0611 | 0.0595 | 0.8392 | 0.1071 | 0.063 | 1.929 | 3.092 | {'base': 'prajjwal1/bert-tiny', 'license': 'Apache-2.0', 'subsample': 8000, 'of_train': 274591, 'epochs': 2, 'batch': 32, 'device': 'cpu', 'train_s': 54.3, 'saved': 'models/bakeoff-bert-ft.pt'} |
| onnx8 | 0.9392 | 0.0644 | 0.0569 | 0.8439 | 0.1131 | 0.0655 | 0.645 | 1.691 | {'base': 'bakeoff bert-tiny', 'quant': 'onnxruntime dynamic INT8', 'bytes': 4683885, 'fp32_bytes': 304060} |
| hashLR | 0.934 | 0.0532 | 0.0801 | 0.7056 | 0.3452 | 0.049 | 0.176 | 0.624 | {'train_n': 274591, 'train_query': 144961, 'train_command': 129630, 'epochs': 2, 'lr': 0.2, 'hsize': 8192, 'seed': 7} |
| skl_lr | 0.9247 | 0.0481 | 0.105 | 0.6423 | 0.0327 | 0.051 | 0.726 | 1.022 | {'vectorizer': 'tfidf word1-2 60k', 'train_n': 274591, 'clf': 'LogisticRegression balanced C=1', 'bytes': 2853668} |
| skl_svc | 0.9311 | 0.0489 | 0.0908 | 0.6957 | 0.0357 | 0.047 | 0.648 | 0.839 | {'vectorizer': 'tfidf word1-2 60k', 'train_n': 274591, 'clf': 'LinearSVC balanced C=0.5', 'bytes': 2853565} |
| cnn | 0.9756 | 0.0257 | 0.0229 | 0.9414 | 0.0417 | 0.0255 | 0.28 | 0.4 | {'arch': 'char-emb32 conv128x2 maxpool linear', 'train_n': 274591, 'epochs': 2, 'train_s': 120.7, 'params': 105154, 'bytes': 423941} |

