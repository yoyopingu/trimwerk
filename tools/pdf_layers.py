"""
Hidden layers stay hidden when pages move to another PDF.

Which layers are off stands in the catalogue, which copying a page leaves behind:
hidden cutting lines were printed. `carry_layers()` brings it along.

It names the layers themselves, not their titles. Ghostscript writes layers of its
own that look the same, and to the document the page goes back into those are
strangers: everything switched off was visible, and printed. So each layer is
numbered before the conversion, which Ghostscript passes on, and afterwards the
number leads back to the real one.
"""
from pikepdf import Array, Dictionary, Name, Stream

_NUMBER = Name("/TwLayer")


def _layers(document):
    known = document.Root.get("/OCProperties")
    layers = known.get("/OCGs") if isinstance(known, Dictionary) else None
    return list(layers) if isinstance(layers, Array) else []


def number_layers(source):
    """Number the layers of an open PDF that is only read. A number that is there
    was given before the document was split, and still counts."""
    for number, layer in enumerate(_layers(source)):
        if isinstance(layer, Dictionary) and _NUMBER not in layer:
            layer[_NUMBER] = number


def carry_layers(source, target):
    """Tell `target`, which got pages of `source`, which layers are hidden."""
    if not _layers(source):
        return
    known = source.Root.OCProperties
    target.Root.OCProperties = target.copy_foreign(
        known if known.is_indirect else source.make_indirect(known))


def carry_colour(source, target):
    """Bring along for which printing condition the colours of `source` were made."""
    intents = source.Root.get("/OutputIntents")
    if isinstance(intents, Array) and len(intents):
        target.Root.OutputIntents = Array([
            target.copy_foreign(item if item.is_indirect else source.make_indirect(item))
            for item in intents if isinstance(item, Dictionary)])


def join_layers(document):
    """Let the numbered layers in `document` be its own again."""
    own = _layers(document)
    if not own:
        return
    known = {layer.objgen for layer in own if isinstance(layer, Dictionary)}

    def real(value):
        if (isinstance(value, Dictionary) and value.is_indirect and _NUMBER in value
                and value.objgen not in known and 0 <= int(value[_NUMBER]) < len(own)
                and isinstance(own[int(value[_NUMBER])], Dictionary)):
            return own[int(value[_NUMBER])]
        return None

    def visit(holder, depth=0):
        if isinstance(holder, Array):
            places = range(len(holder))
        elif isinstance(holder, (Dictionary, Stream)):
            places = list(holder.keys())
        else:
            return
        for place in places:
            value = holder[place]
            layer = real(value)
            if layer is not None:
                holder[place] = layer
            elif depth < 20 and isinstance(value, (Array, Dictionary)) and not value.is_indirect:
                visit(value, depth + 1)

    for thing in document.objects:
        visit(thing)
