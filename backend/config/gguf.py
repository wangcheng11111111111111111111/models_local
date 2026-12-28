"""Small, read-only GGUF structure validator used before accepting uploads."""
import struct
from dataclasses import dataclass
from pathlib import Path


class InvalidGGUF(ValueError):
    pass


@dataclass(frozen=True)
class GGUFInfo:
    version: int
    tensor_count: int
    metadata_count: int
    architecture: str
    has_chat_template: bool


_FIXED_WIDTHS = {
    0: 1,   # UINT8
    1: 1,   # INT8
    2: 2,   # UINT16
    3: 2,   # INT16
    4: 4,   # UINT32
    5: 4,   # INT32
    6: 4,   # FLOAT32
    7: 1,   # BOOL
    10: 8,  # UINT64
    11: 8,  # INT64
    12: 8,  # FLOAT64
}
_TYPE_STRING = 8
_TYPE_ARRAY = 9
# (block_size, encoded_size) for the ggml tensor types supported by the
# installed llama_cpp 0.3.38 (GGML_TYPE_F32 through GGML_TYPE_Q2_0).
_TENSOR_TYPES = {
    0: (1, 4),       # F32
    1: (1, 2),       # F16
    2: (32, 18),     # Q4_0
    3: (32, 20),     # Q4_1
    6: (32, 22),     # Q5_0
    7: (32, 24),     # Q5_1
    8: (32, 34),     # Q8_0
    9: (32, 36),     # Q8_1
    10: (256, 84),   # Q2_K
    11: (256, 110),  # Q3_K
    12: (256, 144),  # Q4_K
    13: (256, 176),  # Q5_K
    14: (256, 210),  # Q6_K
    15: (256, 292),  # Q8_K
    16: (256, 66),   # IQ2_XXS
    17: (256, 74),   # IQ2_XS
    18: (256, 98),   # IQ3_XXS
    19: (256, 50),   # IQ1_S
    20: (32, 18),    # IQ4_NL
    21: (256, 110),  # IQ3_S
    22: (256, 82),   # IQ2_S
    23: (256, 136),  # IQ4_XS
    24: (1, 1),      # I8
    25: (1, 2),      # I16
    26: (1, 4),      # I32
    27: (1, 8),      # I64
    28: (1, 8),      # F64
    29: (256, 56),   # IQ1_M
    30: (1, 2),      # BF16
    34: (256, 54),   # TQ1_0
    35: (256, 66),   # TQ2_0
    39: (32, 17),    # MXFP4
    40: (64, 36),    # NVFP4
    41: (128, 18),   # Q1_0
    42: (64, 18),    # Q2_0
}
_MAX_COUNTS = 2_000_000
_MAX_KEY_BYTES = 1024 * 1024
_MAX_TEMPLATE_BYTES = 16 * 1024 * 1024


class _Reader:
    def __init__(self, file, size):
        self.file = file
        self.size = size

    def _require(self, count):
        if count < 0 or count > self.size - self.file.tell():
            raise InvalidGGUF("文件在 GGUF 头部或元数据区提前结束")

    def read_exact(self, count):
        self._require(count)
        value = self.file.read(count)
        if len(value) != count:
            raise InvalidGGUF("文件在 GGUF 头部或元数据区提前结束")
        return value

    def skip(self, count):
        self._require(count)
        self.file.seek(count, 1)

    def u32(self):
        return struct.unpack("<I", self.read_exact(4))[0]

    def u64(self):
        return struct.unpack("<Q", self.read_exact(8))[0]

    def string(self, limit, keep=False):
        length = self.u64()
        if length > limit:
            raise InvalidGGUF("GGUF 字符串字段超过安全限制")
        self._require(length)
        if keep:
            raw = self.read_exact(length)
        else:
            self.skip(length)
            raw = None
        try:
            return raw.decode("utf-8") if keep else None
        except UnicodeDecodeError as exc:
            raise InvalidGGUF("GGUF 字符串字段不是有效的 UTF-8") from exc


def _skip_array(reader, count):
    element_type = reader.u32()
    length = reader.u64()
    if length > _MAX_COUNTS:
        raise InvalidGGUF("GGUF 元数据数组过大")
    if element_type in _FIXED_WIDTHS:
        width = _FIXED_WIDTHS[element_type]
        if width > 1 and length > (reader.size - reader.file.tell()) // width:
            raise InvalidGGUF("文件在 GGUF 元数据数组内提前结束")
        reader.skip(length * width)
        return count
    if element_type == _TYPE_STRING:
        for _ in range(length):
            reader.string(reader.size)
        return count
    raise InvalidGGUF("GGUF 元数据包含不支持的嵌套或未知数组类型")


def _skip_value(reader, value_type, count):
    if value_type in _FIXED_WIDTHS:
        if count > ((reader.size - reader.file.tell()) // _FIXED_WIDTHS[value_type]):
            raise InvalidGGUF("文件在 GGUF 元数据区提前结束")
        reader.skip(count * _FIXED_WIDTHS[value_type])
        return
    if value_type == _TYPE_STRING:
        for _ in range(count):
            reader.string(reader.size)
        return
    if value_type == _TYPE_ARRAY and count == 1:
        _skip_array(reader, count)
        return
    raise InvalidGGUF("GGUF 元数据包含未知或嵌套数组类型")


def inspect_gguf(path):
    """Validate the header, metadata values, and tensor table without loading weights."""
    path = Path(path)
    with path.open("rb") as file:
        reader = _Reader(file, path.stat().st_size)
        if reader.read_exact(4) != b"GGUF":
            raise InvalidGGUF("文件内容不是 GGUF 模型")
        version = reader.u32()
        if not 1 <= version <= 3:
            raise InvalidGGUF(f"暂不支持 GGUF v{version} 模型文件")
        if version == 1:
            tensor_count = reader.u32()
            metadata_count = reader.u32()
        else:
            tensor_count = reader.u64()
            metadata_count = reader.u64()
        if not 0 < tensor_count <= _MAX_COUNTS or metadata_count > _MAX_COUNTS:
            raise InvalidGGUF("GGUF 张量或元数据数量无效")

        architecture = ""
        has_chat_template = False
        alignment = 32
        for _ in range(metadata_count):
            key = reader.string(_MAX_KEY_BYTES, keep=True)
            value_type = reader.u32()
            if key == "general.architecture" and value_type == _TYPE_STRING:
                architecture = reader.string(_MAX_KEY_BYTES, keep=True)
            elif key == "general.alignment" and value_type == 4:
                alignment = reader.u32()
                if alignment == 0 or alignment & (alignment - 1) or alignment > 1024 * 1024:
                    raise InvalidGGUF("GGUF 对齐值无效")
            elif key == "tokenizer.chat_template" and value_type == _TYPE_STRING:
                template = reader.string(_MAX_TEMPLATE_BYTES, keep=True)
                has_chat_template = bool(template.strip())
            else:
                _skip_value(reader, value_type, 1)

        tensors = []
        for _ in range(tensor_count):
            reader.string(_MAX_KEY_BYTES)
            dimensions = reader.u32()
            if not 1 <= dimensions <= 8:
                raise InvalidGGUF("GGUF 张量维度数量无效")
            shape = []
            for _ in range(dimensions):
                dimension = reader.u64()
                if dimension == 0:
                    raise InvalidGGUF("GGUF 张量包含空维度")
                shape.append(dimension)
            tensor_type = reader.u32()
            offset = reader.u64()  # 相对张量数据区的偏移
            tensors.append((offset, tensor_type, shape))

        data_start = ((reader.file.tell() + alignment - 1) // alignment) * alignment
        available = reader.size - data_start
        if available <= 0:
            raise InvalidGGUF("GGUF 张量数据缺失或文件不完整")
        ranges = []
        for offset, tensor_type, shape in tensors:
            type_info = _TENSOR_TYPES.get(tensor_type)
            if type_info is None:
                raise InvalidGGUF(f"当前 llama.cpp 不支持 GGUF 张量类型 {tensor_type}")
            block_size, block_bytes = type_info
            if shape[0] % block_size:
                raise InvalidGGUF("GGUF 张量第一维不符合量化块大小")
            blocks = shape[0] // block_size
            for dimension in shape[1:]:
                blocks *= dimension
            end = offset + blocks * block_bytes
            if offset % alignment or end > available:
                raise InvalidGGUF("GGUF 张量数据被截断或未按对齐值排列")
            ranges.append((offset, end))
        ranges.sort()
        for previous, current in zip(ranges, ranges[1:]):
            if current[0] < previous[1]:
                raise InvalidGGUF("GGUF 张量数据范围发生重叠")

        return GGUFInfo(
            version=version,
            tensor_count=tensor_count,
            metadata_count=metadata_count,
            architecture=architecture,
            has_chat_template=has_chat_template,
        )
