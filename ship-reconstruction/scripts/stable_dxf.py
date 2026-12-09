"""把 ezdxf 的文档写成每次都一样的字节（图元不变，只固定文档自己的元数据和 CLASSES 段的次序）。

ezdxf 新建的文档带着创建时间、修改时间和两个随机 GUID，每次存盘还会再盖一次“现在”和“是谁写的”；
CLASSES 段是按“用到哪些图元”的集合依次登记的，集合的次序每个进程都不一样。
同一个输入连跑两遍，写出来的 DXF 就不是同一串字节，事后没法用指纹说“这两次写的是同一份证据”。
这里做两件事：用 ezdxf 自己的开关（write_fixed_meta_data_for_testing）把时间、GUID、标记换成固定值；
存盘以前把 CLASSES 段登记全、再按键排序。新建和保存都要经过这里（“是谁建的”是新建时写的，“是谁存的”是保存时写的）。"""
import contextlib
import ezdxf


@contextlib.contextmanager
def fixed_metadata():
    option = ezdxf.options.write_fixed_meta_data_for_testing
    ezdxf.options.write_fixed_meta_data_for_testing = True
    try:
        yield
    finally:
        ezdxf.options.write_fixed_meta_data_for_testing = option


def new(version="R2018", **kwargs):
    with fixed_metadata():
        return ezdxf.new(version, **kwargs)


def sort_classes(doc):
    doc.classes.add_required_classes(doc.dxfversion)
    ordered = sorted(doc.classes.classes.items())
    doc.classes.classes.clear()
    doc.classes.classes.update(ordered)


def saveas(doc, dest):
    with fixed_metadata():
        sort_classes(doc)
        doc.saveas(dest)
