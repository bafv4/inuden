# extras_b.pkl（増発の各停 高島8:06発の本位堂の待ちを30秒延ばしたもの）から終日まで
set -e
export PERF=3.3,60,100 PYTHONIOENCODING=utf-8 PYTHONPATH=../../src
P=cyc3_p33_t2.pkl
cp extras_b.pkl extras.pkl
python ../../src/allday.py $P extras.pkl day_in.pkl > allday.log 2>&1; tail -2 allday.log
HOLD_U="" python ../../src/early.py $P day_in.pkl day_early.pkl > early.log 2>&1; grep -E "できあがり|超過" early.log
KEEP_HOLD="各停,高島,8:06,本位堂" python ../../src/finalize.py $P day_early.pkl day_final.pkl > finalize.log 2>&1; grep -E "仕上げのあとの競合|検査のための入出庫を足したあとの競合|超過|^運用" finalize.log
python ../../src/tracks.py $P day_final.pkl > tracks.log 2>&1; grep -E "^問題" tracks.log | head -3
NOTEST=1 python ../../src/audit.py $P day_final.pkl > audit.log 2>&1; grep -E "競合|同じ種別どうしの追い越し" audit.log | head -3
