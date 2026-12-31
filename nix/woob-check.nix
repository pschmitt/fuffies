# The tests of the Woob source with the real Woob, against an invented bank.
{
  runCommand,
  fuffies,
  woob,
}:
runCommand "fuffies-woob-check" { } ''
  cp -r ${fuffies.source} work && chmod -R u+w work && cd work
  HOME=$TMPDIR FUFFIES_TEST_WOOB=${woob} \
    ${fuffies.testPython}/bin/python -m pytest -q -p no:cacheprovider tests/test_woob.py | tee log
  if grep -q skipped log; then exit 1; fi
  touch $out
''
