"""Pinned official Paradis French assets; two precision variants, one voice."""
REVISION = '3815937c283e9f63aa63791d3b5455b9270e426f'
BASE = 'https://huggingface.co/IvannP/Paradis-TTS/resolve/'+REVISION
ASSETS = {
 'fp32': {
  'text.onnx': (12381548,'aa93a503dfabe8f3d476740329481bb13724118b36c9c1780df8676a4258794a'),
  'prosody.onnx': (4541948,'d76cc58a1df1a98f4bf67eabbe5df41761f3c6c1b1d22a82e2a215a257408274'),
  'decoder.onnx': (15895900,'cf2c0ef8fe8e7ef26b6930c326bdb17bf8e8a3741e949033f326b79c0786f95a'),
  'manifest.json': (3164,'e4c3163e774c92bdd91379114d58da1507d141e4a95cea431c2a4399cbfbdb0a'),
  'vocab.json': (1375,'02762226a6edbbfb28295d0617b333484bf821a3785a59f3cc4b8d1f32a6f2cf')},
 'int8': {
  'text.onnx': (3363142,'1e063f73d4ae771eaae37972169a389eb0e4db5497d428086df50044c0d83bd2'),
  'prosody.onnx': (1243464,'ac8d84cf9813dc105d3fd6080802c65a92bc1cdb680f341b13df4283cae82460'),
  'decoder.onnx': (4580046,'047cd14e5b38c90be23c2c7d68b213b085bf8fb10cfe9b2808f75c10cf110c20'),
  'manifest.json': (3604,'4ba93695d49e3b260499bc6ea2e098afd1e5fca37ce46fbd94beb9ed3a20a13e'),
  'vocab.json': (1375,'02762226a6edbbfb28295d0617b333484bf821a3785a59f3cc4b8d1f32a6f2cf')},
}
