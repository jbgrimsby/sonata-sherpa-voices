#!/usr/bin/env python3
"""Convert an AttentionTail delta graph to FP16 KV-cache storage.

The custom attention op still computes queries, softmax and output accumulation
in FP32. Only state_{0,3,...} and their delta outputs become FP16.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import onnx
from onnx import TensorProto, helper


def rewrite(input_path: Path, output_path: Path) -> None:
    model = onnx.load(str(input_path), load_external_data=False)
    cache_names: list[str] = []

    for node in model.graph.node:
        if node.domain == "pockettts" and node.op_type == "AttentionTail":
            node.op_type = "AttentionTailFp16"
            cache_names.append(node.input[1])

    if not cache_names:
        raise RuntimeError("no pockettts::AttentionTail nodes found")

    cache_names = sorted(set(cache_names), key=lambda name: int(name.split("_")[1]))
    inputs = {value.name: value for value in model.graph.input}
    outputs = {value.name: value for value in model.graph.output}
    producer_by_output = {
        output: node for node in model.graph.node for output in node.output
    }
    casts = []

    for state_name in cache_names:
        state_index = int(state_name.split("_")[1])
        output_name = f"out_state_{state_index}"
        inputs[state_name].type.tensor_type.elem_type = TensorProto.FLOAT16
        outputs[output_name].type.tensor_type.elem_type = TensorProto.FLOAT16

        producer = producer_by_output.get(output_name)
        if producer is None:
            raise RuntimeError(f"no producer found for {output_name}")
        internal_name = output_name + "_fp32"
        producer.output[:] = [
            internal_name if name == output_name else name for name in producer.output
        ]
        casts.append(
            helper.make_node(
                "Cast",
                [internal_name],
                [output_name],
                name=f"/pockettts/CastDeltaState{state_index}ToFp16",
                to=TensorProto.FLOAT16,
            )
        )

    model.graph.node.extend(casts)
    onnx.checker.check_model(model)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    onnx.save(model, str(output_path))
    print(f"converted {len(cache_names)} packed KV states to FP16 storage")
    print(f"wrote {output_path}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    rewrite(args.input, args.output)


if __name__ == "__main__":
    main()
