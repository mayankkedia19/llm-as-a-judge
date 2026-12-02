"""Hand-written C pairs for --mock runs. Pair m13 is a near-copy of m01 (to exercise dedupe)."""
from __future__ import annotations

import json
from pathlib import Path

# (id, cwe, project, vulnerable_version, fixed_version)
PAIRS = [
    ("m01", "CWE-787", "netlib", """int copy_packet(char *dst, const char *src, size_t len)
{
    char buf[64];
    memcpy(buf, src, len);
    memcpy(dst, buf, len);
    return (int)len;
}""", """int copy_packet(char *dst, const char *src, size_t len)
{
    char buf[64];
    if (len > sizeof(buf))
        return -1;
    memcpy(buf, src, len);
    memcpy(dst, buf, len);
    return (int)len;
}"""),
    ("m02", "CWE-476", "imgkit", """int image_width(struct image *img)
{
    struct header *h = img->hdr;
    return h->width;
}""", """int image_width(struct image *img)
{
    if (img == NULL || img->hdr == NULL)
        return 0;
    return img->hdr->width;
}"""),
    ("m03", "CWE-416", "sessiond", """void close_session(struct session *s)
{
    free(s->buffer);
    free(s);
    log_info("closed session %d", s->id);
}""", """void close_session(struct session *s)
{
    int id = s->id;
    free(s->buffer);
    free(s);
    log_info("closed session %d", id);
}"""),
    ("m04", "CWE-787", "strutil", """void set_name(struct user *u, const char *name)
{
    strcpy(u->name, name);
}""", """void set_name(struct user *u, const char *name)
{
    strncpy(u->name, name, sizeof(u->name) - 1);
    u->name[sizeof(u->name) - 1] = '\\0';
}"""),
    ("m05", "CWE-476", "cfgparse", """const char *get_option(struct config *cfg, const char *key)
{
    struct entry *e = find_entry(cfg, key);
    return e->value;
}""", """const char *get_option(struct config *cfg, const char *key)
{
    struct entry *e = find_entry(cfg, key);
    if (!e)
        return NULL;
    return e->value;
}"""),
    ("m06", "CWE-416", "listlib", """void remove_node(struct list *l, struct node *n)
{
    unlink_node(l, n);
    free(n);
    l->last_removed = n->key;
}""", """void remove_node(struct list *l, struct node *n)
{
    unlink_node(l, n);
    l->last_removed = n->key;
    free(n);
}"""),
    ("m07", "CWE-787", "audiodsp", """void fill_samples(short *out, int count, short value)
{
    int i;
    for (i = 0; i <= count; i++)
        out[i] = value;
}""", """void fill_samples(short *out, int count, short value)
{
    int i;
    for (i = 0; i < count; i++)
        out[i] = value;
}"""),
    ("m08", "CWE-476", "usbstack", """int usb_reset(struct usb_dev *dev)
{
    struct usb_ops *ops = dev->ops;
    if (!dev)
        return -ENODEV;
    return ops->reset(dev);
}""", """int usb_reset(struct usb_dev *dev)
{
    if (!dev || !dev->ops)
        return -ENODEV;
    return dev->ops->reset(dev);
}"""),
    ("m09", "CWE-416", "cachectl", """char *cache_get(struct cache *c, int key)
{
    struct item *it = lookup(c, key);
    if (it->expired) {
        free(it->data);
        evict(c, it);
    }
    return it->data;
}""", """char *cache_get(struct cache *c, int key)
{
    struct item *it = lookup(c, key);
    if (it->expired) {
        free(it->data);
        it->data = NULL;
        evict(c, it);
        return NULL;
    }
    return it->data;
}"""),
    ("m10", "CWE-787", "pngdec", """int read_row(FILE *f, unsigned char *row, int width)
{
    unsigned char tmp[256];
    int n = fread(tmp, 1, width, f);
    memcpy(row, tmp, n);
    row[n] = 0;
    return n;
}""", """int read_row(FILE *f, unsigned char *row, int width)
{
    unsigned char tmp[256];
    if (width <= 0 || width >= (int)sizeof(tmp))
        return -1;
    int n = fread(tmp, 1, width, f);
    memcpy(row, tmp, n);
    row[n] = 0;
    return n;
}"""),
    ("m11", "CWE-476", "jsonlite", """double json_number(struct json *root, const char *path)
{
    struct json *node = json_find(root, path);
    return node->num;
}""", """double json_number(struct json *root, const char *path)
{
    struct json *node = json_find(root, path);
    return node ? node->num : 0.0;
}"""),
    ("m12", "CWE-416", "timerq", """void timer_cancel(struct timer *t)
{
    if (t->armed)
        list_del(&t->link);
    kfree(t);
    t->armed = 0;
}""", """void timer_cancel(struct timer *t)
{
    if (t->armed)
        list_del(&t->link);
    t->armed = 0;
    kfree(t);
}"""),
    # near-copy of m01 (a fork that only renamed the function) -> dedupe should drop it
    ("m13", "CWE-787", "netlib-fork", """int copy_packet2(char *dst, const char *src, size_t len)
{
    char buf[64];
    memcpy(buf, src, len);
    memcpy(dst, buf, len);
    return (int)len;
}""", """int copy_packet2(char *dst, const char *src, size_t len)
{
    char buf[64];
    if (len > sizeof(buf))
        return -1;
    memcpy(buf, src, len);
    memcpy(dst, buf, len);
    return (int)len;
}"""),
]


def write_mock_data(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for pid, cwe, project, vul, fix in PAIRS:
            commit = f"mock{pid}" + "0" * 30
            for target, func in ((1, vul), (0, fix)):
                f.write(json.dumps({"commit_id": commit, "target": target, "func": func,
                                    "cwe": [cwe], "project": project}) + "\n")


if __name__ == "__main__":
    from config import ROOT

    write_mock_data(ROOT / "data" / "mock_paired.jsonl")
    print("wrote data/mock_paired.jsonl")
