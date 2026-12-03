#include "stdafx.h"
#include "TCalcFuncSets.h"
#include <math.h>

/* ============================================================================
   通达信 TCalc 插件 —— 严重异动监测（v3 重写版）
   编译后把 dll 拷贝到  通达信安装目录\T0002\dlls\  再在公式管理器里绑定

   ---------------------------------------------------------------------------
   【调用协议】指标端只能这么调，DLL 端也只能这么收：

       指标端：  TDXDLL1(序号, 参数1, 参数2, 参数3)
       比如：    TDXDLL1(1, C, "999999$C"#DAY, 10)

       - 序号     → 注册表 g_CalcFuncSets 里的编号
       - 参数1/2/3 → 都是「整条序列」，C 就是整个收盘价数组，
                     不是某一天的值。第 3 个参数传常数 10 时，
                     传进来也是一条「每个元素都是 10」的数组。

       DLL 端：  void 函数名(int DataLen, float* pfOUT, float* pfArg1,
                            float* pfArg2, float* pfArg3)

       - DataLen  → 上面每个数组的长度（也就是 K 线根数）
       - pfOUT    → 返回值数组，DLL 往里面写，通达信读出来画线
       - pfArg1/2/3 → 就是指标端传进来的三条数组

   本文件只有 5 个函数，全部遵守这个协议，没有任何别的调用方式。

   ---------------------------------------------------------------------------
   【两档严重异动的定义】

       10 日档：连续 10 个交易日内，收盘价相对指数的累计偏离 >= 100%
       30 日档：连续 30 个交易日内，收盘价相对指数的累计偏离 >= 200%

   其中「累计偏离」在数学上就等于「滚动窗口的净超额涨幅」：

       Dev[j] = ( S[j] / S[j-N] - 1 ) * 100     个股 N 日涨幅，单位百分点
              - ( I[j] / I[j-N] - 1 ) * 100     同期指数 N 日涨幅

   注意 Dev 本身就是滚动的：第 j 天的 Dev 用的是 [j-N, j] 这一段，
   所以「第 8 天连板把偏离打上去」这件事，在第 8 天那一根 K 线上的 Dev
   就已经 >= 100 了，不需要等到第 10 天。
   判定时把窗口内每一天都算一遍，任意一天达标就算触发 —— 这就是第 3 点。

   ---------------------------------------------------------------------------
   【异价（价格形式的异动线）】

       异价10[j] = S[j-10] * ( 2 + 指数10日涨幅 )
       异价30[j] = S[j-30] * ( 3 + 指数30日涨幅 )

   代入可得：股价只要涨到异价，偏离刚好等于 100%（或 200%）：
       100% 需要 S 涨幅 = 1 + 指数涨幅      → 乘数 1 + (1 + r) = 2 + r
       200% 需要 S 涨幅 = 2 + 指数涨幅      → 乘数 1 + (2 + r) = 3 + r
   所以异价这条线本身就是「异动价位」，判定和画线用的是同一套口径。

   ---------------------------------------------------------------------------
   【精度】通达信数值按四舍五入显示到设定小数位，但公式引擎是单精度 float，
   公式层没有可靠的 ROUND。所以舍入必须在 DLL 里、用 double 做完再交出去，
   否则 21.405 这种压在半分位上的值会被 float 存成 21.4049997，显示成 21.40，
   与手算差一分钱。所有输出统一过 Round2()。
   ============================================================================ */


/* ---------------------------------------------------------------- 工具函数 */

// 四舍五入到 2 位小数（ROUND_HALF_UP，负数先取绝对值再还原符号）
// 末尾的 a*1e-7 + 1e-7 是容差：float 存 139.655 实际是 139.65499，
// 不留这点余量就会被判成 139.65。容差取相对量，百元价位也够用。
static inline double Round2(double v)
{
    double a = (v < 0.0) ? -v : v;
    a = a * 100.0;
    a = floor(a + 0.5 + a * 1e-7 + 1e-7);
    a = a / 100.0;
    return (v < 0.0) ? -a : a;
}

// 安全除法：分母为 0（停牌、数据缺口、引用品种没数据）时返回 0，不让它炸掉
static inline double SafeDiv(double a, double b)
{
    if (b > 1e-9 || b < -1e-9) return a / b;
    return 0.0;
}

// 指标端第 3 个参数传 10 还是 30，决定用哪一档
static inline int WindowOf(float* pfType)
{
    return (pfType != 0 && pfType[0] >= 30.0) ? 30 : 10;
}

// 对应的异动阈值：10 日档 100%，30 日档 200%
static inline double ThresholdOf(int N)
{
    return (N >= 30) ? 200.0 : 100.0;
}

// 对应的异价乘数：10 日档 2+r，30 日档 3+r
static inline double MultOf(int N)
{
    return (N >= 30) ? 3.0 : 2.0;
}

// 第 j 根 K 线的 N 日累计偏离（百分点，未舍入）
static inline double DevAt(float* S, float* I, int j, int N)
{
    if (j < N) return 0.0;                       // 前面数据不够 N 天
    double sb = S[j - N];
    double ib = I[j - N];
    if (sb <= 0.0 || ib <= 0.0) return 0.0;      // 基准价缺失
    return ((SafeDiv(S[j], sb) - 1.0) - (SafeDiv(I[j], ib) - 1.0)) * 100.0;
}

// 第 j 根 K 线是否已经达到严重异动（判定用舍入后的值，等于阈值也算）
static inline int HitAt(float* S, float* I, int j, int N)
{
    if (j < N) return 0;
    return (Round2(DevAt(S, I, j, N)) >= ThresholdOf(N)) ? 1 : 0;
}

// 从第 i 根往前，在最近 N 个交易日内找最近一次触发，返回距今几个交易日
// 找不到返回 -1
static inline int DaysSinceHit(float* S, float* I, int i, int N)
{
    for (int j = i; j >= i - N + 1; j--) {
        if (j < 0) break;
        if (HitAt(S, I, j, N)) return i - j;     // 0 = 当天触发
    }
    return -1;
}


/* ------------------------------------------------------------ 注册 1：异价 */
/* 指标端： TDXDLL1(1, C, "指数$C"#DAY, 10)   或  ... , 30)
   含义： 价格形式的异动线。股价站上这条线 = 偏离达到 100%(10档)/200%(30档)
   说明： 前面数据不足 N 天时，退化成用第 0 根的收盘价做基准（与原实现一致） */
void DeviationPrice(int DataLen, float* pfOUT, float* pfStockC, float* pfIndexC, float* pfType)
{
    int N = WindowOf(pfType);
    double mult = MultOf(N);

    for (int i = 0; i < DataLen; i++) {
        double v;
        if (i >= N && pfStockC[i - N] > 0.0 && pfIndexC[i - N] > 0.0) {
            // 正常情况：以 N 天前的价格为基准，叠加 (mult + 指数 N 日涨幅)
            double r = SafeDiv(pfIndexC[i], pfIndexC[i - N]) - 1.0;
            v = (double)pfStockC[i - N] * (mult + r);
        }
        else if (DataLen > 0 && pfStockC[0] > 0.0) {
            // 数据不足 N 天：用第一根 K 线做基准
            double r = SafeDiv(pfIndexC[i], pfIndexC[0]) - 1.0;
            v = (double)pfStockC[0] * (mult + r);
        }
        else {
            v = 0.0;
        }
        pfOUT[i] = (float)Round2(v);
    }
}


/* ---------------------------------------------------------- 注册 2：偏离值 */
/* 指标端： TDXDLL1(2, C, "指数$C"#DAY, 10)   或  ... , 30)
   含义： 个股 N 日涨幅 减 指数 N 日涨幅，单位百分点。
          100 表示跑赢指数 100 个百分点，也就是 10 日档的异动线。 */
void DeviationPercetage(int DataLen, float* pfOUT, float* pfStockC, float* pfIndexC, float* pfType)
{
    int N = WindowOf(pfType);

    for (int i = 0; i < DataLen; i++) {
        double dev;
        if (i >= N) {
            dev = DevAt(pfStockC, pfIndexC, i, N);
        }
        else if (DataLen > 0 && pfStockC[0] > 0.0) {
            // 数据不足 N 天：以第一根为基准，口径与 DeviationPrice 保持一致
            dev = ((SafeDiv(pfStockC[i], pfStockC[0]) - 1.0)
                 - (SafeDiv(pfIndexC[i], pfIndexC[0]) - 1.0)) * 100.0;
        }
        else {
            dev = 0.0;
        }
        pfOUT[i] = (float)Round2(dev);
    }
}


/* ------------------------------------------------------ 注册 3：相距几天 */
/* 指标端： TDXDLL1(3, C, "指数$C"#DAY, 10)   或  ... , 30)
   输出：   -1 = 最近 N 个交易日内没触发过
              0 = 就是今天触发的
            1~N = 最近一次触发在几天前
   这是第 3 点的核心：窗口内任意一天达标都算，不是只看今天这一根。
   指标端用  距今 >= 0  就能得到 0/1 的严重异动状态。 */
void AbnormalDays(int DataLen, float* pfOUT, float* pfStockC, float* pfIndexC, float* pfType)
{
    int N = WindowOf(pfType);

    for (int i = 0; i < DataLen; i++) {
        pfOUT[i] = (float)DaysSinceHit(pfStockC, pfIndexC, i, N);
    }
}


/* ---------------------------------------------------- 注册 4：明日成长空间 */
/* 指标端： TDXDLL1(4, C, "指数$C"#DAY, 0)    第 3 个参数随便传，本函数不用
   含义： 距离下一个异动价位还有多少个百分点。
          - 已经触发过（10 日档或 30 日档任一）→ 输出 0，空间已经没了
          - 没触发 → 输出 MIN(10 日档剩余, 30 日档剩余)，与原实现同口径
   原实现是 MIN(TDXDLL1(3), TDXDLL1(4))，不管有没有异动都给出正数，
   会把「已经异动的票」显示成还有空间，这是第三点要修的地方。 */
void TomorrowRoom(int DataLen, float* pfOUT, float* pfStockC, float* pfIndexC, float* pfType)
{
    (void)pfType;

    for (int i = 0; i < DataLen; i++) {
        pfOUT[i] = 0;
        if (i < 11) continue;                       // 与原实现一样，前 11 根不算

        // 已经触发过任何一档 → 空间记 0
        if (DaysSinceHit(pfStockC, pfIndexC, i, 10) >= 0) continue;
        if (DaysSinceHit(pfStockC, pfIndexC, i, 30) >= 0) continue;

        double c10 = pfStockC[i - 10];
        if (c10 <= 0.0) continue;

        // 10 日档：100% 减去「扣掉今天这一天贡献后」的累计偏离
        double dev10   = Round2(DevAt(pfStockC, pfIndexC, i, 10));
        double today10 = (SafeDiv(pfStockC[i - 9], c10) - 1.0) * 100.0;
        double sp      = 100.0 - (dev10 - today10);

        // 30 日档：同样的算法，阈值换 200%
        if (i > 30) {
            double c30 = pfStockC[i - 30];
            if (c30 > 0.0) {
                double dev30   = Round2(DevAt(pfStockC, pfIndexC, i, 30));
                double today30 = (SafeDiv(pfStockC[i - 29], c30) - 1.0) * 100.0;
                double sp29    = 200.0 - (dev30 - today30);
                if (sp29 < sp) sp = sp29;           // 取更近的那条线
            }
        }
        pfOUT[i] = (float)Round2(sp);
    }
}


/* ------------------------------------------------ 注册 5：锁定的异动价位 */
/* 指标端： TDXDLL1(5, C, "指数$C"#DAY, 10)   或  ... , 30)
   输出：   触发之后，钉在「最近一次触发那天」的异价上，形成一条水平线，
            一眼看出当时那条 100%/200% 的线在哪。
            窗口内没触发过 → 输出当天的异价（跟异价线重合，相当于没画）。
   这是给第 2 点用的：让「等于 100% 那个精确位置」在图上有个固定落点。 */
void AbnormalLockPrice(int DataLen, float* pfOUT, float* pfStockC, float* pfIndexC, float* pfType)
{
    int N = WindowOf(pfType);
    double mult = MultOf(N);

    for (int i = 0; i < DataLen; i++) {
        int hitIdx = i;                              // 默认用当天
        for (int j = i; j >= i - N + 1; j--) {       // 往前找最近一次触发
            if (j < 0) break;
            if (HitAt(pfStockC, pfIndexC, j, N)) { hitIdx = j; break; }
        }

        if (hitIdx < N || pfStockC[hitIdx - N] <= 0.0 || pfIndexC[hitIdx - N] <= 0.0) {
            // 数据不足 N 天、或基准价缺失：退回「当天的异价」，
            // 千万不要输出 0，否则会在图的最左边画出一条归零的线把坐标系压扁
            if (i >= N && pfStockC[i - N] > 0.0 && pfIndexC[i - N] > 0.0) {
                double r = SafeDiv(pfIndexC[i], pfIndexC[i - N]) - 1.0;
                pfOUT[i] = (float)Round2((double)pfStockC[i - N] * (mult + r));
            }
            else if (DataLen > 0 && pfStockC[0] > 0.0) {
                double r = SafeDiv(pfIndexC[i], pfIndexC[0]) - 1.0;
                pfOUT[i] = (float)Round2((double)pfStockC[0] * (mult + r));
            }
            else {
                pfOUT[i] = 0;
            }
            continue;
        }

        // 锁定在触发那天的异价
        double r = SafeDiv(pfIndexC[hitIdx], pfIndexC[hitIdx - N]) - 1.0;
        pfOUT[i] = (float)Round2((double)pfStockC[hitIdx - N] * (mult + r));
    }
}


/* -------------------------------------------------------------- 注册表 */

//加载的函数
PluginTCalcFuncInfo g_CalcFuncSets[] =
{
{1,(pPluginFUNC)&DeviationPrice},      // 异价（价格形式的异动线）     参数3=10/30
{2,(pPluginFUNC)&DeviationPercetage},  // 偏离值（百分点）             参数3=10/30
{3,(pPluginFUNC)&AbnormalDays},        // 距最近一次触发的天数           参数3=10/30
{4,(pPluginFUNC)&TomorrowRoom},        // 明日成长空间（已异动归 0）     参数3随意
{5,(pPluginFUNC)&AbnormalLockPrice},   // 触发后锁定的异动价位           参数3=10/30
{0,NULL},
};

//导出给TCalc的注册函数
BOOL RegisterTdxFunc(PluginTCalcFuncInfo** pFun)
{
	if (*pFun == NULL)
	{
		(*pFun) = g_CalcFuncSets;
		return TRUE;
	}
	return FALSE;
}
