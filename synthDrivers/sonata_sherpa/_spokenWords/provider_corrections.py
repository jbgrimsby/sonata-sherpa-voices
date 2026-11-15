"""Exact source-verified provider spelling repairs, never a prose rewrite."""
import re

def correct_spelling(code,text):
 if code=='el':
  # Retained CLDR has two accent marks in this plural. The official school
  # grammar spells the 2000/3000/10000 forms with the single-accent noun.
  text=text.replace('χίλιάδες','χιλιάδες')
  # The same schoolbook's numeral table/declension gives stressed thirteen,
  # unlike standalone three. Repair only a complete generated word; retain
  # neuter forms, inflections, capitals and the selected other numeral variants.
  return re.sub(r'(?<!\w)δεκατρεις(?!\w)','δεκατρείς',text)
 return text
