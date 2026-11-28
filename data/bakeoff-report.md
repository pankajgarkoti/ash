# ash bake-off report (override 3, expanded corpus)

- pool=128008 train=102231 eval=25557 lowband(n, classical conf<0.95)=179 probe=2000 (held-out command sessions, seed 7)
- p99 unit: ms/line on this machine, batch=1. Hard gate: p99 < 50.

| model | eval acc | eval FP | eval FN | low acc | low FP | probe FP | p50 | p99 | train |
|---|---|---|---|---|---|---|---|---|---|
| hashLR | 0.9908 | 0.009 | 0.1087 | 0.8324 | 0.1695 | 0.011 | 0.201 | 6.493 | {'train_n': 102231, 'train_query': 814, 'train_command': 101417, 'epochs': 5, 'lr': 0.2, 'hsize': 8192, 'seed': 7} |
| skl_lr | 0.9944 | 0.0052 | 0.1957 | 1.0 | 0.0 | 0.0075 | 0.898 | 1.702 | {'vectorizer': 'tfidf word1-2 60k', 'train_n': 102231, 'clf': 'LogisticRegression balanced C=1', 'bytes': 2892915} |
| skl_svc | 0.9968 | 0.0024 | 0.413 | 0.9888 | 0.0 | 0.003 | 0.834 | 1.621 | {'vectorizer': 'tfidf word1-2 60k', 'train_n': 102231, 'clf': 'LinearSVC balanced C=0.5', 'bytes': 2892812} |
| cnn | 0.9984 | 0.0 | 0.8913 | 0.9888 | 0.0 | 0.0 | 0.374 | 0.543 | {'arch': 'char-emb32 conv128x2 maxpool linear', 'train_n': 102231, 'epochs': 2, 'train_s': 76.1, 'params': 105154, 'bytes': 423941} |
| bert | 0.9933 | 0.0066 | 0.0435 | 0.9553 | 0.0452 | 0.005 | 3.0 | 6.802 | {'base': 'prajjwal1/bert-tiny', 'license': 'Apache-2.0', 'subsample': 4814, 'of_train': 102231, 'epochs': 2, 'batch': 32, 'device': 'cpu', 'train_s': 45.9, 'saved': 'models/bakeoff-bert-ft.pt'} |
| onnx8 | 0.9936 | 0.0063 | 0.0435 | 0.9553 | 0.0452 | 0.005 | 1.142 | 5.323 | {'base': 'bakeoff bert-tiny', 'quant': 'onnxruntime dynamic INT8', 'bytes': 4683885, 'fp32_bytes': 304060} |

