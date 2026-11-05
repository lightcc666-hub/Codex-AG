import unittest,importlib.util,pathlib,ast,copy,re
ROOT=pathlib.Path('/workspace/Codex-AG-action-pit')
s=importlib.util.spec_from_file_location('reviewed_symbol_encoding',ROOT/'apps/api/symbol_encoding.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
def convert(s,src='DOTTED_V1',dst='COMPACT_V1'):return m.convert_symbol(s,source_format=src,target_format=dst)
class Review(unittest.TestCase):
 def test_all_ascii_codes_have_unique_reversible_encoding(self):
  expected={f'{e}.{p}{n:03}' for e,prefixes in [('SH',['600','601','603','605']),('SZ',['000','001','002','003'])] for p in prefixes for n in range(1000)}
  result={convert(s):s for s in expected};self.assertEqual(len(result),8000)
  for compact,dotted in result.items():self.assertEqual(convert(compact,'COMPACT_V1','DOTTED_V1'),dotted)
 def test_ascii_dot_zero_padding_case_and_whitespace_are_not_normalized(self):
  for v in ['sz000001','SZ.000001\r','SZ.000001\t','SZ.000001\u200b','SZ．000001','SZ.000\u0660\u0660\u0661','SZ.000001.SH','SZ.00001','SH.688001','SH.000001','SZ.600000']:
   with self.subTest(v=v),self.assertRaises(ValueError):convert(v)
 def test_formats_cannot_be_guessed(self):
  for src,dst in [('AUTO','DOTTED_V1'),('DOTTED_V1',None),([], 'COMPACT_V1')]:
   with self.assertRaises(ValueError):convert('SH.600000',src,dst)
  with self.assertRaises(ValueError):convert('SH600000')
 def test_instrument_ids_remain_registry_owned(self):
  for s in ['ins_SH_600000','ins_600000','600000','600000.SH']:
   with self.assertRaises(ValueError):convert(s)
 def test_universe_all_or_nothing_order_and_capacity(self):
  values=[f'SZ.000{i:03}' for i in range(1000)];before=copy.deepcopy(values)
  result=m.convert_universe(values,source_format='DOTTED_V1',target_format='COMPACT_V1');self.assertEqual(result[0],'SZ000000');self.assertEqual(result[-1],'SZ000999');self.assertEqual(values,before)
  for candidate in [values+['SH.600000'],['SZ.000001','SZ.000001'],['SZ.000001','SZ000001']]:
   before=copy.deepcopy(candidate)
   with self.assertRaises(ValueError):m.convert_universe(candidate,source_format='DOTTED_V1',target_format='COMPACT_V1')
   self.assertEqual(candidate,before)
 def test_engine_still_expects_dotted_reference_exchange(self):
  text=(ROOT/'apps/api/portfolio_engine.py').read_text();self.assertIn("symbol.split('.')[0]",text)
  self.assertEqual(convert('SZ000001','COMPACT_V1','DOTTED_V1').split('.')[0],'SZ')
 def test_pure_syntax_adapter_has_no_auth_or_runtime_dependencies(self):
  tree=ast.parse((ROOT/'apps/api/symbol_encoding.py').read_text());imports=[]
  for node in ast.walk(tree):
   if isinstance(node,ast.Import):imports.extend(a.name for a in node.names)
   elif isinstance(node,ast.ImportFrom):imports.append(node.module)
  self.assertEqual(set(imports),{'__future__','re'})
 def test_ascii_scope_matches_current_bar_regex(self):
  tree=ast.parse((ROOT/'apps/api/data.py').read_text());bar=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='DailyBar');field=next(n for n in bar.body if isinstance(n,ast.AnnAssign) and n.target.id=='symbol');pattern=next(k.value.value for k in field.value.keywords if k.arg=='pattern')
  for compact in ['SH600000','SH601999','SH603001','SH605000','SZ000001','SZ001999','SZ002000','SZ003999']:
   value=convert(compact,'COMPACT_V1','DOTTED_V1');self.assertIsNotNone(re.fullmatch(pattern,value))
if __name__=='__main__':unittest.main(verbosity=2)
