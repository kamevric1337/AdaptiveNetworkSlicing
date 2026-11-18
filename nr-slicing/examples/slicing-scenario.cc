// SPDX-License-Identifier: GPL-2.0-only

/**
 * @file
 * @ingroup nr-slicing
 *
 * Main simulation scenario of the elastic/predictive slicing study.
 *
 * One gNB (3.5 GHz, 20 MHz, numerology 1, 53 RBGs of 1 PRB, 3GPP UMi) serves three slices
 * (0 = eMBB, 1 = URLLC, 2 = mMTC) in the downlink. Static UEs are dropped uniformly over an
 * annulus around the gNB. Each slice's offered load follows a per-epoch trace: the slice rate
 * is split evenly over its UEs, and each UE receives a Poisson packet stream at that rate.
 * The per-slice RBG quota of NrMacSchedulerOfdmaSlicedPf is either fixed (static shares) or
 * read per epoch from a file, so any allocation policy can be computed offline and replayed
 * on the same scenario and the same trace.
 *
 * Input CSV files (header line required, one row per epoch, slices in the order above):
 *   --trace      epoch,embb,urllc,mmtc   offered load of each slice (bit/s)
 *   --quotaFile  epoch,embb,urllc,mmtc   RBG quota of each slice
 *
 * Link adaptation (default): sub-band CQI of 4 PRBs measured on periodic CSI-RS (every 10
 * slots), without the 3GPP [-1,+2] clamping, and the DL MCS of an allocation is chosen from the
 * sub-bands it covers (McsCsiSource = AVG_SPEC_EFF). With the 5G-LENA default (wideband CQI from
 * PDSCH only) the static channel's frequency selectivity made 10-45 % of the TBs fail, and the
 * HARQ retransmissions, which take whole slots, coupled the slices. --subbandCqi=0 restores it.
 * CSI feedback uses CSI-RS (channel) + CSI-IM (interference), not the PDSCH: the PDSCH-based
 * interference covariance counts the own gNB's PDSCH to other UEs on other RBs as interference,
 * so under load every UE reported a low CQI there and the MCS collapsed (e.g. 23 -> 10).
 *
 * Output (in --outDir, prefixed by --tag):
 *   <tag>_epochs.csv  one row per epoch and slice. Packet statistics are attributed to the
 *                     epoch in which the packet was GENERATED (gen_*, rx_*, lost_pkts, delay_*);
 *                     arr_bits counts bits by arrival time; used_rbg_mean averages over all
 *                     slots of the epoch (slots without new DL data count as 0).
 *                     rlc_drops counts packets discarded by the gNB RLC (full buffer, or PDCP
 *                     discarding once the head-of-line delay exceeds the bearer delay budget,
 *                     300 ms for the default 5QI 9 bearer) in the epoch of the drop.
 *   <tag>_ues.csv     UE placement and slice membership.
 *   <tag>_ue_epochs.csv  (with --ueStats) the same packet/TB counters per UE and epoch.
 */

#include "ns3/applications-module.h"
#include "ns3/core-module.h"
#include "ns3/internet-module.h"
#include "ns3/mobility-module.h"
#include "ns3/nr-mac-scheduler-ofdma-sliced-pf.h"
#include "ns3/nr-module.h"
#include "ns3/point-to-point-module.h"
#include "ns3/trace-poisson-client.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <sstream>

using namespace ns3;

NS_LOG_COMPONENT_DEFINE("SlicingScenario");

namespace
{

constexpr uint32_t NUM_SLICES = 3;
const std::array<std::string, NUM_SLICES> SLICE_NAMES{"embb", "urllc", "mmtc"};

/// Statistics of one slice in one epoch
struct SliceEpochStats
{
    uint32_t quota{0};          ///< RBG quota in force during the epoch
    uint64_t usedRbgSum{0};     ///< Sum over slots of RBGs used by new data
    uint64_t schedSlots{0};     ///< Slots in which new DL data of any slice was scheduled
    uint64_t tbNew{0};          ///< DL transport blocks sent for the first time
    uint64_t tbNack{0};         ///< DL HARQ NACKs (each triggers a retransmission)
    uint64_t mcsSum{0};         ///< Sum of MCS over new transport blocks
    uint64_t genPkts{0};        ///< Packets generated in the epoch
    uint64_t genBits{0};        ///< Bits generated in the epoch
    uint64_t rxPkts{0};         ///< Packets generated in the epoch and received
    uint64_t rxBits{0};         ///< Bits generated in the epoch and received
    uint64_t arrBits{0};        ///< Bits received during the epoch (any generation epoch)
    uint64_t rlcDrops{0};       ///< Packets dropped by the gNB RLC during the epoch
    std::vector<double> delays; ///< Delays (ms) of received packets generated in the epoch
};

/// Statistics of one UE in one epoch (no delay samples are kept, to bound memory)
struct UeEpochStats
{
    uint32_t genPkts{0};   ///< Packets generated in the epoch
    uint32_t rxPkts{0};    ///< Packets generated in the epoch and received
    uint32_t rlcDrops{0};  ///< Packets dropped by the gNB RLC during the epoch
    double delaySum{0};    ///< Sum of delays (ms) of received packets generated in the epoch
    double delayMax{0};    ///< Largest such delay (ms)
    uint32_t tbNew{0};     ///< New DL transport blocks
    uint32_t tbNack{0};    ///< DL HARQ NACKs
    uint32_t tbLowMcs{0};  ///< New transport blocks with MCS <= 2
    uint64_t mcsSum{0};    ///< Sum of MCS over new transport blocks
    uint64_t tbBytes{0};   ///< Bytes of new transport blocks
};

std::vector<std::array<SliceEpochStats, NUM_SLICES>> g_stats;
std::map<uint32_t, uint64_t> g_ueRxBits; ///< Received bits per UE index (whole run)
std::map<uint16_t, uint32_t> g_rntiSlice; ///< RNTI -> slice of the data UEs
std::map<uint16_t, uint32_t> g_rntiUe;    ///< RNTI -> UE index
bool g_ueStatsOn = true;
std::vector<std::vector<UeEpochStats>> g_ueStats; ///< [epoch][ue]
Time g_origin;
Time g_epoch;

/// Epoch index of a time, or -1 if outside the recorded epochs
int64_t
EpochOf(Time t)
{
    if (t < g_origin)
    {
        return -1;
    }
    const int64_t e = (t - g_origin).GetInteger() / g_epoch.GetInteger();
    return e < static_cast<int64_t>(g_stats.size()) ? e : -1;
}

void
OnTx(uint32_t slice, uint32_t ue, Ptr<const Packet> packet)
{
    const int64_t e = EpochOf(Simulator::Now());
    if (e >= 0)
    {
        g_stats[e][slice].genPkts++;
        g_stats[e][slice].genBits += packet->GetSize() * 8;
        if (g_ueStatsOn)
        {
            g_ueStats[e][ue].genPkts++;
        }
    }
}

void
OnRx(uint32_t slice,
     uint32_t ue,
     Ptr<const Packet> packet,
     const Address& /* from */,
     const Address& /* to */,
     const SeqTsSizeHeader& header)
{
    const uint64_t bits = header.GetSize() * 8;
    g_ueRxBits[ue] += bits;
    const int64_t arrival = EpochOf(Simulator::Now());
    if (arrival >= 0)
    {
        g_stats[arrival][slice].arrBits += bits;
    }
    const int64_t gen = EpochOf(header.GetTs());
    if (gen >= 0)
    {
        auto& s = g_stats[gen][slice];
        s.rxPkts++;
        s.rxBits += bits;
        const double delayMs = (Simulator::Now() - header.GetTs()).GetSeconds() * 1e3;
        s.delays.push_back(delayMs);
        if (g_ueStatsOn)
        {
            auto& u = g_ueStats[gen][ue];
            u.rxPkts++;
            u.delaySum += delayMs;
            u.delayMax = std::max(u.delayMax, delayMs);
        }
    }
}

void
OnSliceAllocation(Time now, const std::vector<uint32_t>& /* quotas */, const std::vector<uint32_t>& used)
{
    const int64_t e = EpochOf(now);
    if (e >= 0)
    {
        for (uint32_t s = 0; s < NUM_SLICES; ++s)
        {
            g_stats[e][s].usedRbgSum += used[s];
            g_stats[e][s].schedSlots++;
        }
    }
}

void
OnDlScheduling(NrSchedulingCallbackInfo info)
{
    const int64_t e = EpochOf(Simulator::Now());
    auto it = g_rntiSlice.find(info.m_rnti);
    if (e < 0 || it == g_rntiSlice.end())
    {
        return;
    }
    auto& st = g_stats[e][it->second];
    // This trace fires for new data only (ndi == 1); retransmissions are counted via NACKs.
    st.tbNew++;
    st.mcsSum += info.m_mcs;
    if (g_ueStatsOn)
    {
        auto& u = g_ueStats[e][g_rntiUe[info.m_rnti]];
        u.tbNew++;
        u.mcsSum += info.m_mcs;
        u.tbLowMcs += info.m_mcs <= 2 ? 1 : 0;
        u.tbBytes += info.m_tbSize;
    }
}

void
OnDlHarqFeedback(const DlHarqInfo& info)
{
    const int64_t e = EpochOf(Simulator::Now());
    auto it = g_rntiSlice.find(info.m_rnti);
    if (e >= 0 && it != g_rntiSlice.end() && !info.IsReceivedOk())
    {
        g_stats[e][it->second].tbNack++;
        if (g_ueStatsOn)
        {
            g_ueStats[e][g_rntiUe[info.m_rnti]].tbNack++;
        }
    }
}

/// gNB RLC TxDrop; the RNTI is read from the config path ".../UeMap/<rnti>/..."
void
OnRlcTxDrop(std::string context, Ptr<const Packet> /* packet */)
{
    const auto pos = context.find("/UeMap/");
    NS_ABORT_MSG_IF(pos == std::string::npos, "Unexpected TxDrop context " << context);
    const auto rnti = static_cast<uint16_t>(std::stoul(context.substr(pos + 7)));
    const int64_t e = EpochOf(Simulator::Now());
    auto it = g_rntiSlice.find(rnti);
    if (e >= 0 && it != g_rntiSlice.end())
    {
        g_stats[e][it->second].rlcDrops++;
        if (g_ueStatsOn)
        {
            g_ueStats[e][g_rntiUe[rnti]].rlcDrops++;
        }
    }
}

/// Read a CSV with a header line and rows "epoch,v0,v1,v2"; returns the values per row
std::vector<std::array<double, NUM_SLICES>>
ReadEpochCsv(const std::string& path)
{
    std::ifstream in(path);
    NS_ABORT_MSG_IF(!in.is_open(), "Cannot open " << path);
    std::vector<std::array<double, NUM_SLICES>> rows;
    std::string line;
    std::getline(in, line); // header
    while (std::getline(in, line))
    {
        if (line.empty())
        {
            continue;
        }
        std::replace(line.begin(), line.end(), ',', ' ');
        std::istringstream ss(line);
        int64_t epoch;
        std::array<double, NUM_SLICES> v;
        ss >> epoch >> v[0] >> v[1] >> v[2];
        NS_ABORT_MSG_IF(ss.fail(), "Malformed line in " << path << ": " << line);
        NS_ABORT_MSG_IF(epoch != static_cast<int64_t>(rows.size()),
                        "Epochs in " << path << " must be 0, 1, 2, ... (got " << epoch << ")");
        rows.push_back(v);
    }
    return rows;
}

/// Nearest-rank percentile of a sorted vector
double
Percentile(const std::vector<double>& sorted, double p)
{
    if (sorted.empty())
    {
        return NAN;
    }
    const size_t rank = static_cast<size_t>(std::ceil(p / 100.0 * sorted.size()));
    return sorted[std::max<size_t>(rank, 1) - 1];
}

} // namespace

int
main(int argc, char* argv[])
{
    std::string traceFile;
    std::string quotaFile;
    std::string staticShares = "0.5,0.3,0.2";
    uint32_t numEpochs = 0;
    Time epochDuration = Seconds(1);
    Time warmup = MilliSeconds(500);
    Time drain = Seconds(1);
    std::array<uint32_t, NUM_SLICES> numUes{4, 4, 10};
    std::array<uint32_t, NUM_SLICES> pktSize{1400, 200, 100};
    uint32_t rlcBufferBytes = 200 * 1024;
    double txPowerDbm = 30.0;
    double minDistance = 10.0;
    double maxDistance = 100.0;
    std::string outDir = ".";
    std::string tag = "run";
    bool ueStats = true;
    bool subbandCqi = true;
    uint32_t csiFlags = CQI_CSI_RS | CQI_CSI_IM;
    bool subbandCqiClamping = false;
    uint32_t subbandSize = 4;
    std::string pmSearch = "ns3::NrPmSearchFull";
    std::string mcsCsiSource = "AVG_SPEC_EFF";

    CommandLine cmd(__FILE__);
    cmd.AddValue("trace", "Offered-load trace CSV (epoch,embb,urllc,mmtc in bit/s)", traceFile);
    cmd.AddValue("quotaFile", "Per-epoch RBG quota CSV; overrides staticShares", quotaFile);
    cmd.AddValue("staticShares", "Static quota shares embb,urllc,mmtc (floor of share*RBGs)", staticShares);
    cmd.AddValue("numEpochs", "Number of epochs to simulate (0 = all trace rows)", numEpochs);
    cmd.AddValue("epoch", "Epoch duration", epochDuration);
    cmd.AddValue("warmup", "Time before epoch 0 (attachment, slice mapping)", warmup);
    cmd.AddValue("drain", "Extra time after the last epoch to deliver queued packets", drain);
    cmd.AddValue("nEmbb", "Number of eMBB UEs", numUes[0]);
    cmd.AddValue("nUrllc", "Number of URLLC UEs", numUes[1]);
    cmd.AddValue("nMmtc", "Number of mMTC UEs", numUes[2]);
    cmd.AddValue("pktEmbb", "eMBB packet size (bytes)", pktSize[0]);
    cmd.AddValue("pktUrllc", "URLLC packet size (bytes)", pktSize[1]);
    cmd.AddValue("pktMmtc", "mMTC packet size (bytes)", pktSize[2]);
    cmd.AddValue("rlcBuffer", "RLC UM transmission buffer per bearer (bytes)", rlcBufferBytes);
    cmd.AddValue("txPower", "gNB TX power (dBm)", txPowerDbm);
    cmd.AddValue("minDistance", "Minimum gNB-UE distance (m)", minDistance);
    cmd.AddValue("maxDistance", "Maximum gNB-UE distance (m)", maxDistance);
    cmd.AddValue("outDir", "Output directory", outDir);
    cmd.AddValue("tag", "Output file prefix", tag);
    cmd.AddValue("ueStats", "Also write per-UE per-epoch statistics", ueStats);
    cmd.AddValue("subbandCqi",
                 "Report sub-band CQI (PDSCH-based PMI search) and pick the DL MCS from the "
                 "sub-bands of the allocated RBGs instead of the wideband CQI",
                 subbandCqi);
    cmd.AddValue("csiFlags",
                 "NrHelper CsiFeedbackFlags with --subbandCqi (sum of 1 PDSCH, 2 CSI-RS, "
                 "4 CSI-IM; 3 = PDSCH-based interference, see above)",
                 csiFlags);
    cmd.AddValue("subbandCqiClamping",
                 "Clamp sub-band CQI to [-1,+2] around the wideband CQI (3GPP 2-bit report)",
                 subbandCqiClamping);
    cmd.AddValue("subbandSize", "PRBs per CQI sub-band (with --subbandCqi)", subbandSize);
    cmd.AddValue("pmSearch", "Precoding matrix search type (with --subbandCqi)", pmSearch);
    cmd.AddValue("mcsCsiSource",
                 "NrMacSchedulerNs3::McsCsiSource with --subbandCqi "
                 "(AVG_MCS, AVG_SPEC_EFF, AVG_SINR, WIDEBAND_MCS)",
                 mcsCsiSource);
    cmd.Parse(argc, argv);

    NS_ABORT_MSG_IF(traceFile.empty(), "--trace is required");
    auto trace = ReadEpochCsv(traceFile);
    if (numEpochs == 0 || numEpochs > trace.size())
    {
        numEpochs = trace.size();
    }
    trace.resize(numEpochs);
    NS_ABORT_MSG_IF(numEpochs == 0, "Empty trace");

    g_origin = warmup;
    g_epoch = epochDuration;
    g_stats.resize(numEpochs);
    g_ueStatsOn = ueStats;
    const Time trafficEnd = g_origin + g_epoch * numEpochs;
    const Time simTime = trafficEnd + drain;

    Config::SetDefault("ns3::NrRlcUm::MaxTxBufferSize", UintegerValue(rlcBufferBytes));

    // --- Topology ---------------------------------------------------------------------
    NodeContainer gnbNodes;
    gnbNodes.Create(1);
    std::array<NodeContainer, NUM_SLICES> ueNodes;
    NodeContainer allUeNodes;
    for (uint32_t s = 0; s < NUM_SLICES; ++s)
    {
        ueNodes[s].Create(numUes[s]);
        allUeNodes.Add(ueNodes[s]);
    }
    if (g_ueStatsOn)
    {
        g_ueStats.assign(numEpochs, std::vector<UeEpochStats>(allUeNodes.GetN()));
    }

    MobilityHelper mobility;
    mobility.SetMobilityModel("ns3::ConstantPositionMobilityModel");
    mobility.Install(gnbNodes);
    mobility.Install(allUeNodes);
    gnbNodes.Get(0)->GetObject<MobilityModel>()->SetPosition(Vector(0, 0, 10));
    // Uniform over the annulus area; depends only on the run number
    auto uniform = CreateObject<UniformRandomVariable>();
    uniform->SetStream(1000);
    for (uint32_t i = 0; i < allUeNodes.GetN(); ++i)
    {
        const double r = std::sqrt(uniform->GetValue(minDistance * minDistance,
                                                     maxDistance * maxDistance));
        const double angle = uniform->GetValue(0, 2 * M_PI);
        allUeNodes.Get(i)->GetObject<MobilityModel>()->SetPosition(
            Vector(r * std::cos(angle), r * std::sin(angle), 1.5));
    }

    auto epcHelper = CreateObject<NrPointToPointEpcHelper>();
    auto beamformingHelper = CreateObject<IdealBeamformingHelper>();
    beamformingHelper->SetAttribute("BeamformingMethod",
                                    TypeIdValue(QuasiOmniDirectPathBeamforming::GetTypeId()));
    auto nrHelper = CreateObject<NrHelper>();
    nrHelper->SetBeamformingHelper(beamformingHelper);
    nrHelper->SetEpcHelper(epcHelper);
    nrHelper->SetAttribute("NumRbPerRbg", UintegerValue(1));
    nrHelper->SetSchedulerTypeId(NrMacSchedulerOfdmaSlicedPf::GetTypeId());
    if (subbandCqi)
    {
        NrHelper::MimoPmiParams pmi;
        pmi.pmSearchMethod = pmSearch;
        pmi.rankLimit = 1;
        pmi.subbandSize = static_cast<uint8_t>(subbandSize);
        nrHelper->SetupMimoPmi(pmi); // switches CsiFeedbackFlags to CQI_PDSCH_MIMO
        nrHelper->SetPmSearchAttribute("SubbandCqiClamping", BooleanValue(subbandCqiClamping));
        nrHelper->SetAttribute("CsiFeedbackFlags", UintegerValue(csiFlags));
        nrHelper->SetSchedulerAttribute("McsCsiSource", StringValue(mcsCsiSource));
    }

    CcBwpCreator ccBwpCreator;
    CcBwpCreator::SimpleOperationBandConf bandConf(3.5e9, 20e6, 1);
    OperationBandInfo band = ccBwpCreator.CreateOperationBandContiguousCc(bandConf);
    auto channelHelper = CreateObject<NrChannelHelper>();
    channelHelper->ConfigureFactories("UMi", "Default", "ThreeGpp");
    channelHelper->SetChannelConditionModelAttribute("UpdatePeriod", TimeValue(MilliSeconds(0)));
    channelHelper->AssignChannelsToBands({band});
    BandwidthPartInfoPtrVector allBwps = CcBwpCreator::GetAllBwps({band});

    NetDeviceContainer gnbDevs = nrHelper->InstallGnbDevice(gnbNodes, allBwps);
    std::array<NetDeviceContainer, NUM_SLICES> ueDevs;
    NetDeviceContainer allUeDevs;
    for (uint32_t s = 0; s < NUM_SLICES; ++s)
    {
        ueDevs[s] = nrHelper->InstallUeDevice(ueNodes[s], allBwps);
        allUeDevs.Add(ueDevs[s]);
    }
    int64_t stream = 1;
    stream += nrHelper->AssignStreams({.gnbDevs = gnbDevs, .ueDevs = allUeDevs});

    auto gnbPhy = NrHelper::GetGnbPhy(gnbDevs.Get(0), 0);
    gnbPhy->SetAttribute("Numerology", UintegerValue(1));
    gnbPhy->SetAttribute("TxPower", DoubleValue(txPowerDbm));
    // The cell (and thus the PHY RB count) is otherwise configured only at attachment time.
    DynamicCast<NrGnbNetDevice>(gnbDevs.Get(0))->ConfigureCell();
    const uint32_t numRbg = gnbPhy->GetRbNum();
    NS_ABORT_MSG_IF(numRbg == 0, "gNB PHY has no RBs configured");
    const uint64_t slotsPerEpoch = g_epoch.GetInteger() / gnbPhy->GetSlotPeriod().GetInteger();

    auto scheduler =
        DynamicCast<NrMacSchedulerOfdmaSlicedPf>(NrHelper::GetScheduler(gnbDevs.Get(0), 0));
    NS_ABORT_MSG_IF(!scheduler, "gNB scheduler is not NrMacSchedulerOfdmaSlicedPf");
    scheduler->TraceConnectWithoutContext("SliceAllocation", MakeCallback(&OnSliceAllocation));
    NrHelper::GetGnbMac(gnbDevs.Get(0), 0)
        ->TraceConnectWithoutContext("DlScheduling", MakeCallback(&OnDlScheduling));
    NrHelper::GetGnbMac(gnbDevs.Get(0), 0)
        ->TraceConnectWithoutContext("DlHarqFeedback", MakeCallback(&OnDlHarqFeedback));

    auto [remoteHost, remoteHostAddr] = epcHelper->SetupRemoteHost("100Gb/s", 2500, Seconds(0));
    InternetStackHelper internet;
    internet.Install(allUeNodes);
    std::array<Ipv4InterfaceContainer, NUM_SLICES> ueIfaces;
    for (uint32_t s = 0; s < NUM_SLICES; ++s)
    {
        ueIfaces[s] = epcHelper->AssignUeIpv4Address(ueDevs[s]);
    }
    nrHelper->AttachToClosestGnb(allUeDevs, gnbDevs);

    // --- Quotas -----------------------------------------------------------------------
    std::vector<std::vector<uint32_t>> quotas(numEpochs);
    if (!quotaFile.empty())
    {
        auto rows = ReadEpochCsv(quotaFile);
        NS_ABORT_MSG_IF(rows.size() < numEpochs,
                        quotaFile << " has " << rows.size() << " epochs, need " << numEpochs);
        for (uint32_t e = 0; e < numEpochs; ++e)
        {
            for (double q : rows[e])
            {
                NS_ABORT_MSG_IF(q < 0 || q != std::floor(q), "Quotas must be non-negative integers");
                quotas[e].push_back(static_cast<uint32_t>(q));
            }
        }
    }
    else
    {
        std::vector<double> shares;
        std::string token;
        std::istringstream ss(staticShares);
        while (std::getline(ss, token, ','))
        {
            shares.push_back(std::stod(token));
        }
        NS_ABORT_MSG_IF(shares.size() != NUM_SLICES, "staticShares needs 3 values");
        std::vector<uint32_t> q;
        for (double share : shares)
        {
            q.push_back(static_cast<uint32_t>(std::floor(share * numRbg)));
        }
        std::fill(quotas.begin(), quotas.end(), q);
    }
    scheduler->SetSliceQuotas(quotas[0]); // also used during warmup
    for (uint32_t e = 0; e < numEpochs; ++e)
    {
        for (uint32_t s = 0; s < NUM_SLICES; ++s)
        {
            g_stats[e][s].quota = quotas[e][s];
        }
        if (e > 0)
        {
            Simulator::Schedule(g_origin + g_epoch * e,
                                &NrMacSchedulerOfdmaSlicedPf::SetSliceQuotas,
                                scheduler,
                                quotas[e]);
        }
    }

    // RNTIs exist only after attachment: map them to slices before traffic starts.
    Simulator::Schedule(g_origin - MilliSeconds(100), [=] {
        uint32_t ue = 0;
        for (uint32_t s = 0; s < NUM_SLICES; ++s)
        {
            for (uint32_t i = 0; i < ueDevs[s].GetN(); ++i)
            {
                const uint16_t rnti =
                    DynamicCast<NrUeNetDevice>(ueDevs[s].Get(i))->GetRrc()->GetRnti();
                NS_ABORT_MSG_IF(rnti == 0, "A UE is not attached before traffic starts");
                scheduler->SetUeSlice(rnti, s);
                g_rntiSlice[rnti] = s;
                g_rntiUe[rnti] = ue++;
            }
        }
        // Data radio bearers exist once the UEs are attached
        Config::Connect("/NodeList/*/DeviceList/*/$ns3::NrGnbNetDevice/NrGnbRrc/UeMap/*/"
                        "DataRadioBearerMap/*/NrRlc/TxDrop",
                        MakeCallback(&OnRlcTxDrop));
    });
    NS_ABORT_MSG_IF(g_origin < MilliSeconds(200), "Warmup too short for attachment");

    // --- Traffic ----------------------------------------------------------------------
    const uint16_t port = 1234;
    ApplicationContainer sinks;
    ApplicationContainer clients;
    uint32_t ueIndex = 0;
    for (uint32_t s = 0; s < NUM_SLICES; ++s)
    {
        std::vector<double> perUeRates;
        for (const auto& row : trace)
        {
            perUeRates.push_back(row[s] / numUes[s]);
        }
        for (uint32_t i = 0; i < ueNodes[s].GetN(); ++i)
        {
            PacketSinkHelper sinkHelper("ns3::UdpSocketFactory",
                                        InetSocketAddress(Ipv4Address::GetAny(), port));
            sinkHelper.SetAttribute("EnableSeqTsSizeHeader", BooleanValue(true));
            auto sink = sinkHelper.Install(ueNodes[s].Get(i));
            sink.Get(0)->TraceConnectWithoutContext("RxWithSeqTsSize",
                                                    MakeBoundCallback(&OnRx, s, ueIndex++));
            sinks.Add(sink);

            auto client = CreateObject<TracePoissonClient>();
            client->SetAttribute("Remote",
                                 AddressValue(InetSocketAddress(ueIfaces[s].GetAddress(i), port)));
            client->SetAttribute("PacketSize", UintegerValue(pktSize[s]));
            client->SetRateSchedule(g_origin, g_epoch, perUeRates);
            client->TraceConnectWithoutContext("Tx", MakeBoundCallback(&OnTx, s, ueIndex - 1));
            stream += client->AssignStreams(stream);
            remoteHost->AddApplication(client);
            clients.Add(client);
        }
    }
    sinks.Start(Seconds(0));
    clients.Start(g_origin);
    clients.Stop(trafficEnd);

    // Progress report for long runs
    for (uint32_t e = 10; e < numEpochs; e += 10)
    {
        Simulator::Schedule(g_origin + g_epoch * e, [e, numEpochs] {
            std::cerr << "epoch " << e << "/" << numEpochs << std::endl;
        });
    }

    Simulator::Stop(simTime);
    Simulator::Run();

    // --- Output -----------------------------------------------------------------------
    const std::string prefix = outDir + "/" + tag;
    {
        std::ofstream ues(prefix + "_ues.csv");
        NS_ABORT_MSG_IF(!ues.is_open(), "Cannot write " << prefix << "_ues.csv");
        ues << "ue,slice,imsi,rnti,distance_m,rx_mbps\n";
        uint32_t idx = 0;
        for (uint32_t s = 0; s < NUM_SLICES; ++s)
        {
            for (uint32_t i = 0; i < ueDevs[s].GetN(); ++i)
            {
                auto dev = DynamicCast<NrUeNetDevice>(ueDevs[s].Get(i));
                const Vector p = ueNodes[s].Get(i)->GetObject<MobilityModel>()->GetPosition();
                ues << idx << "," << SLICE_NAMES[s] << "," << dev->GetImsi() << ","
                    << dev->GetRrc()->GetRnti() << "," << std::hypot(p.x, p.y) << ","
                    << g_ueRxBits[idx] / (g_epoch * g_stats.size()).GetSeconds() / 1e6 << "\n";
                ++idx;
            }
        }
    }
    std::ofstream out(prefix + "_epochs.csv");
    NS_ABORT_MSG_IF(!out.is_open(), "Cannot write " << prefix << "_epochs.csv");
    out << "epoch,slice,quota_rbg,used_rbg_mean,sched_slots,offered_bps,gen_pkts,gen_bits,rx_pkts,rx_bits,"
           "lost_pkts,arr_bits,delay_mean_ms,delay_p50_ms,delay_p99_ms,delay_max_ms,tb_new,tb_nack,"
           "mcs_mean,rlc_drops\n";
    out << std::setprecision(6);
    for (uint32_t e = 0; e < numEpochs; ++e)
    {
        for (uint32_t s = 0; s < NUM_SLICES; ++s)
        {
            auto& st = g_stats[e][s];
            std::sort(st.delays.begin(), st.delays.end());
            double mean = NAN;
            if (!st.delays.empty())
            {
                double sum = 0;
                for (double d : st.delays)
                {
                    sum += d;
                }
                mean = sum / st.delays.size();
            }
            out << e << "," << SLICE_NAMES[s] << "," << st.quota << ","
                << double(st.usedRbgSum) / slotsPerEpoch << "," << st.schedSlots << ","
                << trace[e][s] << ","
                << st.genPkts << "," << st.genBits << "," << st.rxPkts << "," << st.rxBits << ","
                << st.genPkts - st.rxPkts << "," << st.arrBits << "," << mean << ","
                << Percentile(st.delays, 50) << "," << Percentile(st.delays, 99) << ","
                << (st.delays.empty() ? NAN : st.delays.back()) << "," << st.tbNew << ","
                << st.tbNack << "," << (st.tbNew ? double(st.mcsSum) / st.tbNew : NAN) << ","
                << st.rlcDrops << "\n";
        }
    }
    if (g_ueStatsOn)
    {
        std::ofstream ue(prefix + "_ue_epochs.csv");
        NS_ABORT_MSG_IF(!ue.is_open(), "Cannot write " << prefix << "_ue_epochs.csv");
        ue << "epoch,ue,gen_pkts,rx_pkts,rlc_drops,delay_mean_ms,delay_max_ms,tb_new,tb_nack,"
              "tb_low_mcs,mcs_mean,tb_bytes\n";
        ue << std::setprecision(6);
        for (uint32_t e = 0; e < numEpochs; ++e)
        {
            for (uint32_t i = 0; i < g_ueStats[e].size(); ++i)
            {
                const auto& u = g_ueStats[e][i];
                ue << e << "," << i << "," << u.genPkts << "," << u.rxPkts << "," << u.rlcDrops
                   << "," << (u.rxPkts ? u.delaySum / u.rxPkts : NAN) << ","
                   << (u.rxPkts ? u.delayMax : NAN) << "," << u.tbNew << "," << u.tbNack << ","
                   << u.tbLowMcs << "," << (u.tbNew ? double(u.mcsSum) / u.tbNew : NAN) << ","
                   << u.tbBytes << "\n";
            }
        }
    }
    std::cerr << "wrote " << prefix << "_epochs.csv (" << numEpochs << " epochs, " << numRbg
              << " RBGs)" << std::endl;

    Simulator::Destroy();
    return 0;
}
