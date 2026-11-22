# 候補 t2 から終日のダイヤまで（data/p33t で実行）
set -e
export PERF=3.3,60,100 PYTHONIOENCODING=utf-8 PYTHONPATH=../../src
P=cyc3_p33_t2.pkl
python ../../src/morning_run.py $P > morning.log 2>&1; tail -1 morning.log
PERF_QUIET=1 ORIGIN=0 WT=3 TIME=300 EXTRAS="急行,犬塚:2;急行,蓮木市:2;各停,高島:2" KGAP="急行:300" python ../../src/extras_opt.py $P extras_a.pkl > extras.log 2>&1; grep -E "OPTIMAL|FEASIBLE|増発 |既存の判定|解が" extras.log
cp extras_a.pkl extras.pkl
python ../../src/allday.py $P extras.pkl day_in.pkl > allday.log 2>&1; tail -2 allday.log
HOLD_U="" python ../../src/early.py $P day_in.pkl day_early.pkl > early.log 2>&1; grep -E "奥雲線の各停（上り）|できあがり|超過" early.log
python ../../src/finalize.py $P day_early.pkl day_final.pkl > finalize.log 2>&1; grep -E "仕上げのあとの競合|検査のための入出庫を足したあとの競合|超過|^運用" finalize.log
python ../../src/tracks.py $P day_final.pkl > tracks.log 2>&1; grep -E "問題" tracks.log | head -3
NOTEST=1 python ../../src/audit.py $P day_final.pkl > audit.log 2>&1; grep -E "競合|同じ種別どうしの追い越し" audit.log | head -3
