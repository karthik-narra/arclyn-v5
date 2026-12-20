"""Bounded human-readable projection of already redacted report data."""
from collections import Counter
from datetime import datetime, timezone
from textwrap import wrap


def project(data, section, index):
    sections = data["sections"]
    info = index["summary"]
    metrics = info["metrics"]
    repository = data["repository"]
    name = repository or "Local snapshot"
    if info.get("origin") == "local":
        name = "Local project"
    counts = [
        ("Parsed files", metrics.get("successful_files")),
        ("Failed files", metrics.get("failed_files")),
        ("Skipped files", metrics.get("skipped_files")),
        ("Nodes", len(index["nodes"])),
        ("Relationships", len(index["edges"])),
        ("Findings", info["quality"]["metrics"].get("total_findings")),
    ]
    groups = []

    def add(title, rows, limit=8):
        rows = list(rows)
        display = [[str(a)[:95], str(b)[:250] if b is not None else "Unknown"] for a, b in rows[:limit]]
        if not display:
            display = [["Coverage", "No matching rows in this snapshot"]]
        if len(rows) > limit:
            display.append(["Scope", f"Showing {limit} of {len(rows)} rows. See JSON for detail."])
        groups.append(dict(name=title, rows=display))

    analysis = data["analysis"]
    add("Snapshot", [("Saved (UTC)", analysis["created"]),
                     ("Experimental ML", analysis["ml_status"]),
                     ("Coverage notes", ", ".join(analysis["warnings"]) or "No reported omissions")])
    for key, value in sections.items():
        if key == "architecture":
            add("Source coverage", value["metrics"].items())
            add("Files by language", value["languages"].items())
        elif key == "graph":
            add("Static relationships", Counter(e["type"] for e in value["edges"]).most_common())
        elif key in {"impact", "dependencies"}:
            add(key.title(), [("Cycle groups", len(value["cycles"])), ("Isolated nodes", len(value["isolated"])),
                              ("Scope", value["limitations"])])
            if key == "impact":
                add("Potential impact", [("Target", value["root"]), ("Upstream nodes", value["blast_radius"]),
                                         ("Depth", value["depth"]), ("Related test files", len(value["related_tests"]))])
                add("Affected files", ((path, "Review upstream behavior") for path in value["affected_files"]))
            else:
                add("Most connected nodes", ((m["id"], f'{m["fan_in"]} incoming / {m["fan_out"]} outgoing')
                    for m in sorted(value["metrics"], key=lambda m: -m["fan_in"]-m["fan_out"])))
        elif key in {"quality", "security"}:
            add(key.title()+" review", ((str(row.get("file_path", ""))+" L"+str(row.get("start_line", "?")),
                f'{row.get("rule_id", "")} / {row.get("severity", "")} / '+str(row.get("explanation", row.get("message", "Review finding"))))
                for row in value["findings"]))
        elif key == "risk":
            add("Experimental risk", [("Status", value.get("reason", value.get("status"))), ("Target", value["target"]),
                ("Use", "Review prioritization only. Scores cannot certify a release.")]+
                [(k.title(), value[k]) for k in ("version","threshold","scored") if k in value]+
                [(row["path"], row["score"]) for row in value.get("rows", [])])
        elif key == "tests":
            add("Test ideas / not executed", ((c["symbol"], c["suggestion"]) for c in value["cases"]))
        elif key == "languages":
            add("Language coverage", list(value["counts"].items())+[("Limits", value["limits"])])
        elif key == "intelligence":
            turns = [t for t in value["turns"] if t]
            add("Index and retrieval", [("Embedding", value["index"]["provider"]), ("Chunks", value["index"]["chunks"]),
                ("Recorded turns", len(turns))]+[(t.get("method"), str(t.get("total_ms", "unknown"))+" ms") for t in turns[-5:]])
        elif key == "comparison":
            add("Previous revision", [("Snapshot", value["previous"]), ("Scope", value["limitations"])])
            add("Change counts", ((k+" / "+label, len(items)) for k in ("files","symbols","relationships")
                                  for label,items in value[k].items()), 10)
        elif key == "conversation":
            add("Conversation", [("Turns", len(value)), ("Scope", "Use a private chat export to read the text.")])
        else:
            add(key.title(), value.items())
    total = counts[0][1]
    return dict(title=section.title()+" report", repository=str(name)[:96],
                generated=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                summary=f"{total} files parsed. {counts[-1][1]} static findings recorded. "+
                ("Partial coverage. Review failed or skipped files and graph limits." if
                analysis["warnings"] else "Review the findings against source before making changes."),
                metrics=[[k, str(v) if v is not None else "Unknown"] for k,v in counts],groups=groups)


def literal(value):
    # Use PDF standard fonts. Preserve unsupported glyphs as explicit Unicode escapes.
    value = " ".join(str(value).split()).encode("cp1252", "backslashreplace")
    return value.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)").decode("latin1")


def pdf(data):
    """A4 vector document with base-14 fonts, bounded tables and cross references."""
    b = data["brief"]
    pages = []
    ink, grey, violet = ".09 .12 .22", ".29 .33 .42", ".29 .24 .71"

    def box(x,y,w,h,color):
        pages[-1].append(f"{color} rg {x} {y} {w} {h} re f")

    def text(x,y,value,size=10,color=ink,bold=False):
        pages[-1].append(f"BT /F{2 if bold else 1} {size} Tf {color} rg {x} {y} Td ({literal(value)}) Tj ET")

    def new():
        pages.append([])
        box(0, 777, 595, 65, ink)
        text(38, 800, "Arclyn    /    "+b["title"], 16, "1 1 1", True)
        text(421, 800, b["generated"], 10, "1 1 1")
        text(38, 749, b["repository"][:53], 11, violet, True)
        text(38, 730, "Revision   "+data["snapshot"], 9, grey)
        return 699

    def lines(value,width):
        return wrap(str(value).encode("cp1252","backslashreplace").decode("cp1252"),width) or [""]

    y = new()
    text(38,y,"Executive summary",17,ink,True)
    y -= 23
    for line in lines(b["summary"],78):
        text(38,y,line)
        y -= 15
    y -= 12
    for i,(label,count) in enumerate(b["metrics"]):
        x,top = 38+(i%3)*174,y-(i//3)*57
        box(x,top-51,165,50,".94 .95 .99")
        text(x+10,top-17,label,9,grey)
        text(x+10,top-39,count,15,violet,True)
    y -= 142
    groups = b["groups"]+[dict(name="Method and limitations",rows=[
        ("Method","Static syntax analysis and graph projections over saved, redacted evidence. Counts describe the represented snapshot."),
        ("Interpretation",data["limitations"]),("Export","Summary rows are bounded. JSON contains the available structured detail. Non-Latin glyphs use escaped code points.")])]
    for group in groups:
        for i,(label,value) in enumerate(group["rows"]):
            left,right = lines(label,18),lines(value,38)
            for column in (left,right):
                if len(column)>43:
                    column[42:] = ["... see JSON"]
            height = 13*max(len(left),len(right))+11
            if y-height-(32 if i==0 else 0)<57:
                y = new()
            if i==0 or y==699:
                text(38,y,group["name"]+(" (continued)" if i else ""),13,violet,True)
                y -= 18
            box(38,y-height,520,height,".966 .97 .99" if not i%2 else "1 1 1")
            for x,column in ((45,left),(215,right)):
                for j,line in enumerate(column):
                    text(x,y-15-j*13,line,9,grey if x==45 else ink,x==45)
            if group["name"]=="Files by language" and value.isdigit():
                total=sum(int(v) for _,v in group["rows"] if v.isdigit())
                box(242,y-15,round(285*int(value)/max(1,total)),7,violet)
            y -= height
        y -= 27
    objects = ["<< /Type /Catalog /Pages 2 0 R >>",
               "<< /Type /Pages /Kids ["+" ".join(f"{5+i*2} 0 R" for i in range(len(pages)))+f"] /Count {len(pages)} >>"]
    for font in ("Helvetica","Helvetica-Bold"):
        objects.append(f"<< /Type /Font /Subtype /Type1 /BaseFont /{font} /Encoding /WinAnsiEncoding >>")
    for i,commands in enumerate(pages):
        pages_index = len(objects)+2
        commands.append(f"BT /F1 9 Tf {grey} rg 38 29 Td (ARCLYN     /     STATIC EVIDENCE) Tj 440 0 Td ({i+1} / {len(pages)}) Tj ET")
        stream = "\n".join(commands)+"\n"
        objects.extend(["<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "+
                         f"/Contents {pages_index} 0 R >>", f"<< /Length {len(stream)} >>\nstream\n{stream}endstream"])
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i,obj in enumerate(objects,1):
        offsets.append(len(out))
        out.extend(f"{i} 0 obj\n{obj}\nendobj\n".encode("latin1"))
    start = len(out)
    out.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        out.extend(f"{offset:010} 00000 n \n".encode())
    out.extend(f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())
    return bytes(out)
