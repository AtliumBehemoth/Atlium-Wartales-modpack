"""Tiny assembler for adding new functions to a HashLink (v7) bytecode via crashlink.

Everything is looked up by NAME (classes, fields, functions) so the mod keeps
working across game updates as long as those names exist.
"""
import re

from crashlink import core, disasm
from crashlink.opcodes import opcodes as OPS


class PatchError(Exception):
    pass


class Ctx:
    def __init__(self, code):
        self.code = code
        self.S = code.strings.value
        self._hdr = None
        self._funcs = None
        self._objs = None
        self._sglob = {}
        self._dbgfile = None

    # ---------- types ----------
    def objs(self):
        if self._objs is None:
            self._objs = {}
            for i, t in enumerate(self.code.types):
                if isinstance(t.definition, core.Obj):
                    self._objs.setdefault(self.S[t.definition.name.value], i)
        return self._objs

    def t(self, name):
        """type index by name: class name, or primitive: void,i32,f64,bool,dyn,bytes."""
        prim = {"void": 0, "u8": 1, "u16": 2, "i32": 3, "i64": 4, "f32": 5, "f64": 6,
                "bool": 7, "bytes": 8, "dyn": 9}
        if name in prim:
            k = prim[name]
            for i, t in enumerate(self.code.types):
                if t.kind.value == k:
                    return i
            raise PatchError("no primitive type " + name)
        if name.startswith("null<") and name.endswith(">"):
            inner = self.t(name[5:-1])
            for i, t in enumerate(self.code.types):
                if t.kind.value == 19 and t.definition.type.value == inner:
                    return i
            raise PatchError("no type " + name)
        o = self.objs().get(name)
        if o is not None:
            return o
        for i, t in enumerate(self.code.types):
            if t.kind.value == 18 and disasm.type_name(self.code, t) == name:  # enum
                return i
        raise PatchError("type not found: " + name)

    def fun_type(self, args, ret):
        """index of a HFUN type with these arg/ret type indices (created if missing)."""
        for i, t in enumerate(self.code.types):
            if t.kind.value == 10:
                d = t.definition
                if d.ret.value == ret and [a.value for a in d.args] == list(args):
                    return i
        nt = core.Type()
        nt.kind = core.SerialisableInt()
        nt.kind.length = 1
        nt.kind.value = 10
        f = core.Fun()
        f.args = [core.tIndex(a) for a in args]
        f.nargs = core.VarInt(len(args))
        f.ret = core.tIndex(ret)
        nt.definition = f
        self.code.types.append(nt)
        self.code.cached_all = None
        return len(self.code.types) - 1

    def field(self, tidx, name):
        """field index of `name` in an Obj (including superclass fields) or Virtual type."""
        t = self.code.types[tidx]
        d = t.definition
        if isinstance(d, core.Virtual):
            for i, f in enumerate(d.fields):
                if self.S[f.name.value] == name:
                    return i
            raise PatchError("virtual field %s not found" % name)
        chain = []
        while True:
            chain.append(d)
            sup = d.super.value
            if sup < 0 or not isinstance(self.code.types[sup].definition, core.Obj):
                break
            d = self.code.types[sup].definition
        names = []
        for dd in reversed(chain):
            names += [self.S[f.name.value] for f in dd.fields]
        if name not in names:
            raise PatchError("field %s not found in %s" % (name, disasm.type_name(self.code, t)))
        return len(names) - 1 - names[::-1].index(name)

    def field_type(self, tidx, name):
        t = self.code.types[tidx]
        d = t.definition
        if isinstance(d, core.Virtual):
            return d.fields[self.field(tidx, name)].type.value
        chain = []
        while True:
            chain.append(d)
            sup = d.super.value
            if sup < 0 or not isinstance(self.code.types[sup].definition, core.Obj):
                break
            d = self.code.types[sup].definition
        allf = []
        for dd in reversed(chain):
            allf += list(dd.fields)
        return allf[self.field(tidx, name)].type.value

    # ---------- functions ----------
    def headers(self):
        if self._hdr is None:
            self._hdr = {}
            rx = re.compile(r"^f@(\d+) (?:static )?(\S+) \(")
            for f in self.code.functions:
                m = rx.match(disasm.func_header(self.code, f))
                if m:
                    self._hdr.setdefault(m.group(2), int(m.group(1)))
            for n in self.code.natives:
                self._hdr.setdefault("native " + self.S[n.lib.value] + "." + self.S[n.name.value], n.findex.value)
        return self._hdr

    def fn(self, name):
        f = self.headers().get(name)
        if f is None:
            raise PatchError("function not found: " + name)
        return f

    def function(self, findex):
        if self._funcs is None:
            self._funcs = {f.findex.value: f for f in self.code.functions}
        return self._funcs.get(findex)

    def next_findex(self):
        m = max([f.findex.value for f in self.code.functions] + [n.findex.value for n in self.code.natives])
        return m + 1

    # ---------- constants ----------
    def int_index(self, v):
        for i, x in enumerate(self.code.ints):
            if x.value == v:
                return i
        si = core.SerialisableInt()
        si.length = 4
        si.value = v
        self.code.ints.append(si)
        return len(self.code.ints) - 1

    def float_index(self, v):
        for i, x in enumerate(self.code.floats):
            if x.value == v:
                return i
        sf = core.SerialisableF64()
        sf.value = float(v)
        self.code.floats.append(sf)
        return len(self.code.floats) - 1

    def string(self, s):
        return self.code.strings.find_or_add(s)

    def string_global(self, s):
        """Haxe String object constant: global of type String + Constant(str index, ints index of utf16 len)."""
        s = s.replace("ё", "е").replace("Ё", "Е")  # the game font has no "ё" glyph
        if s in self._sglob:
            return self._sglob[s]
        g = len(self.code.global_types)
        self.code.global_types.append(core.tIndex(self.t("String")))
        c = core.Constant()
        c._global = core.gIndex(g)
        c.fields = [core.VarInt(self.string(s)), core.VarInt(self.int_index(len(s.encode("utf-16-le")) // 2))]
        self.code.constants.append(c)
        self._sglob[s] = g
        return g

    def dbg_file(self):
        if self._dbgfile is None:
            self._dbgfile = self.code.debugfiles.find_or_add("autobattle/Mod.hx")
        return self._dbgfile

    def new_global(self, tidx):
        self.code.global_types.append(core.tIndex(tidx))
        return len(self.code.global_types) - 1

    def arg_type(self, fname, i):
        f = self.function(self.fn(fname))
        if f is None:  # native
            n = [n for n in self.code.natives if n.findex.value == self.fn(fname)][0]
            return self.code.types[n.type.value].definition.args[i].value
        return self.code.types[f.type.value].definition.args[i].value

    def ret_type(self, fname):
        f = self.function(self.fn(fname))
        return self.code.types[f.type.value].definition.ret.value

    def pindex(self, cls, name):
        d = self.code.types[self.t(cls)].definition
        for p in d.protos:
            if self.S[p.name.value] == name:
                return p.pindex.value
        raise PatchError("proto %s.%s not found" % (cls, name))

    def set_proto(self, cls, name, findex):
        """Redirect virtual method `cls.name` to function findex. Returns old findex."""
        d = self.code.types[self.t(cls)].definition
        for p in d.protos:
            if self.S[p.name.value] == name:
                old = p.findex.value
                p.findex.value = findex
                return old
        raise PatchError("proto %s.%s not found" % (cls, name))


class Label:
    def __init__(self):
        self.pos = None


def _mk(name, kw):
    df = {}
    for k, kind in OPS[name].items():
        v = kw[k]
        cls = core.Opcode.TYPE_MAP[kind]
        if kind == "Regs":
            obj = core.Regs()
            obj.value = [core.Reg(x) for x in v]
        elif isinstance(v, Label):
            obj = core.VarInt(0)
        elif kind == "InlineBool":
            obj = core.InlineBool()
            obj.value = bool(v)
            obj.varint.value = 1 if v else 0
        else:
            obj = cls(v)
        df[k] = obj
    return core.Opcode(name, df)


class FB:
    """Function builder. Registers are typed; jumps take Label objects."""

    def __init__(self, ctx, name, args, ret):
        self.ctx = ctx
        self.name = name
        self.args = list(args)
        self.ret = ret
        self.regs = list(args)
        self.ops = []
        self.fixups = []  # (op_index, label)
        self.line = 1

    def reg(self, t):
        self.regs.append(t if isinstance(t, int) else self.ctx.t(t))
        return len(self.regs) - 1

    def label(self):
        return Label()

    def mark(self, lab, loop=False):
        lab.pos = len(self.ops)
        if loop:  # backward jump targets must be OLabel
            self.emit("Label")

    def emit(self, name, **kw):
        o = _mk(name, kw)
        for k, v in kw.items():
            if isinstance(v, Label):
                self.fixups.append((len(self.ops), k, v))
        self.ops.append(o)
        return len(self.ops) - 1

    # sugar -------------------------------------------------------------
    def const_i(self, v, dst=None):
        dst = self.reg("i32") if dst is None else dst
        self.emit("Int", dst=dst, ptr=self.ctx.int_index(v))
        return dst

    def const_f(self, v, dst=None):
        dst = self.reg("f64") if dst is None else dst
        self.emit("Float", dst=dst, ptr=self.ctx.float_index(v))
        return dst

    def const_s(self, s, dst=None):
        dst = self.reg("String") if dst is None else dst
        self.emit("GetGlobal", dst=dst, **{"global": self.ctx.string_global(s)})
        return dst

    def getf(self, obj, tobj, name, dst=None):
        ft = self.ctx.field_type(tobj, name)
        dst = self.reg(ft) if dst is None else dst
        self.emit("Field", dst=dst, obj=obj, field=self.ctx.field(tobj, name))
        return dst

    def setf(self, obj, tobj, name, src):
        self.emit("SetField", obj=obj, field=self.ctx.field(tobj, name), src=src)

    def call(self, fname, args, ret_type=None, dst=None):
        fi = self.ctx.fn(fname) if isinstance(fname, str) else fname
        if dst is None:
            dst = self.reg(ret_type if ret_type is not None else "void")
        n = len(args)
        if n == 0:
            self.emit("Call0", dst=dst, fun=fi)
        elif n <= 4:
            kw = {"arg%d" % i: a for i, a in enumerate(args)}
            self.emit("Call%d" % n, dst=dst, fun=fi, **kw)
        else:
            self.emit("CallN", dst=dst, fun=fi, args=args)
        return dst

    def s_add(self, a, b):
        dst = self.reg("String")
        return self.call("$String.__add__", [a, b], dst=dst)

    def to_str(self, v):
        """any register -> String via Std.string(Dyn). ToDyn only boxes VALUE types (int/float/bool);
        a String register is returned as is (null-safe), other objects are passed through a dyn register."""
        t = self.regs[v]
        if t == self.ctx.t("String"):
            out = self.const_s("null")
            lab = Label()
            self.emit("JNull", reg=v, offset=lab)
            self.emit("Mov", dst=out, src=v)
            self.mark(lab)
            return out
        d = self.reg("dyn")
        if self.ctx.code.types[t].kind.value not in (1, 2, 3, 4, 5, 6, 7):  # not a value type
            self.emit("Mov", dst=d, src=v)
            return self.call("$Std.string", [d], "String")
        self.emit("ToDyn", dst=d, src=v)
        return self.call("$Std.string", [d], "String")

    def f_to_istr(self, f):
        """float -> rounded int -> String"""
        i = self.call("hxd.$Math.round", [f], "i32")
        return self.to_str(i)

    def finish(self):
        for idx, key, lab in self.fixups:
            if lab.pos is None:
                raise PatchError("unmarked label in " + self.name)
            self.ops[idx].df[key].value = lab.pos - (idx + 1)
        ctx = self.ctx
        f = core.Function()
        f.type = core.tIndex(ctx.fun_type(self.args, self.ret))
        f.findex = core.fIndex(ctx.next_findex())
        f.regs = [core.tIndex(r) for r in self.regs]
        f.ops = self.ops
        f.has_debug = bool(ctx.code.has_debug_info)
        f.version = ctx.code.version.value
        f.lname = core.VarInt(ctx.string(self.name) + 1)
        f.calls = [op.df["fun"] for op in self.ops if op.op in ("Call0", "Call1", "Call2", "Call3", "Call4", "CallN") and "fun" in op.df]
        if f.has_debug:
            dbg = core.DebugInfo()
            fid = ctx.dbg_file()
            dbg.value = [core.fileRef(fid=fid, line=i + 1) for i in range(len(self.ops))]
            f.debuginfo = dbg
            f.nassigns = core.VarInt(0)
            f.assigns = []
        ctx.code.functions.append(f)
        ctx._funcs = None
        ctx.code._findex_map = None
        return f.findex.value
