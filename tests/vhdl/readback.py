"""Write a VHDL testbench that prints every constant of densha_const_pkg as nvc
sees it, and parse what it prints. Proves the emitted VHDL text means the values
the generator intended (aggregate order, 2-D index order, padding, renames).

Drafted with generative AI (Claude Opus, Stage 1 coder session)."""


def tb_source(entries, out_name="readback.txt"):
    o = ["library ieee;", "use std.textio.all;", "use work.densha_const_pkg.all;",
         "entity tb_readback is end entity;", "architecture sim of tb_readback is begin",
         "process", "  file f : text open write_mode is \"{}\";".format(out_name),
         "  variable l : line;", "begin"]
    for e in entries:
        n = e.name
        if e.kind == "int":
            o.append('  write(l, string\'("{} ")); write(l, {}); writeline(f, l);'.format(n, n))
        elif e.kind == "str":
            o.append('  write(l, string\'("{} ")); write(l, {}); writeline(f, l);'.format(n, n))
        elif e.kind == "array":
            o.append("  for i in {}'range loop".format(n))
            o.append('    write(l, string\'("{} ")); write(l, i); write(l, string\'(" ")); '
                     'write(l, {}(i)); writeline(f, l);'.format(n, n))
            o.append("  end loop;")
        elif e.kind == "matrix":
            o.append("  for i in {}'range(1) loop for j in {}'range(2) loop".format(n, n))
            o.append('    write(l, string\'("{} ")); write(l, i); write(l, string\'(" ")); '
                     'write(l, j); write(l, string\'(" ")); write(l, {}(i, j)); '
                     'writeline(f, l);'.format(n, n))
            o.append("  end loop; end loop;")
    o += ['  report "TB_READBACK DONE";', "  wait;", "end process;", "end architecture;"]
    return "\n".join(o) + "\n"


def parse(text):
    """{name: value}: ints and strings as scalars, arrays as dicts i -> v,
    matrices as dicts (i, j) -> v."""
    out = {}
    for line in text.splitlines():
        parts = line.split(" ")
        name = parts[0]
        if len(parts) == 2:
            v = parts[1]
            out[name] = int(v) if v.lstrip("-").isdigit() else v
        elif len(parts) == 3:
            out.setdefault(name, {})[int(parts[1])] = int(parts[2])
        elif len(parts) == 4:
            out.setdefault(name, {})[(int(parts[1]), int(parts[2]))] = int(parts[3])
        else:
            raise ValueError(line)
    return out


def expected(entries):
    out = {}
    for e in entries:
        if e.kind in ("int", "str"):
            out[e.name] = e.value
        elif e.kind == "array":
            out[e.name] = dict(enumerate(e.value))
        else:
            out[e.name] = dict(((i, j), v) for i, r in enumerate(e.value) for j, v in enumerate(r))
    return out
