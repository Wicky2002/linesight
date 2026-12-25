# resnet18-stage3.onnx

ResNet-18 up to the end of its third stage, used by the anomaly model's third check (`../network.py`).

- **From:** `resnet18-v1-7.onnx`, [ONNX Model Zoo](https://huggingface.co/onnxmodelzoo/resnet18-v1-7),
  sha256 `4e8f8653e7a2222b3904cc3fe8e304cd8b339ce1d05fd24688162f86fb6df52c`. Trained on ImageNet.
- **Licence:** Apache 2.0 ([LICENSE](LICENSE)), not this repo's MIT.
- **Changed:** the fourth stage and the classifier are removed and two inner layers are made outputs
  (11 MB instead of 47). The numbers in the layers that remain are untouched. Made by
  `backend/scripts/trim_network.py`; sha256 `e3aa99cd68b495644d8142555f3e619d49a75ea75672d50cc5688f816d915f91`.
