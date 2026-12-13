import numpy

for nom, valeur in (("complex", complex), ("float", float), ("int", int), ("bool", bool), ("object", object)):
    if nom not in numpy.__dict__:
        setattr(numpy, nom, valeur)
