// SPDX-License-Identifier: GPL-2.0-only

/**
 * @file
 * @ingroup nr-slicing
 *
 * Validation of NrMacSchedulerOfdmaSlicedPf.
 *
 * One gNB, three UEs (one per slice) at the same distance with LOS channels, saturated DL
 * UDP traffic. The RBG quotas start as 50/30/20 % and are switched to 20/30/50 % half-way.
 * Expected: in every slot each slice uses at most its quota (all of it, since traffic is
 * saturated), throughput shares follow the quota shares, and the new quotas apply at once.
 */

#include "ns3/applications-module.h"
#include "ns3/core-module.h"
#include "ns3/internet-module.h"
#include "ns3/mobility-module.h"
#include "ns3/nr-mac-scheduler-ofdma-sliced-pf.h"
#include "ns3/nr-module.h"
#include "ns3/point-to-point-module.h"

#include <cmath>
#include <iomanip>
#include <iostream>

using namespace ns3;

NS_LOG_COMPONENT_DEFINE("SlicingQuotaValidation");

namespace
{

/// Per-phase statistics collected from the SliceAllocation trace
struct PhaseStats
{
    uint64_t slots{0};                ///< Number of traced slots
    std::vector<uint64_t> usedSum;    ///< Sum of used RBGs per slice
    std::vector<uint64_t> overQuota;  ///< Slots in which a slice used more than its quota
    std::vector<uint32_t> firstQuota; ///< Quotas seen in the first traced slot of the phase
};

std::vector<PhaseStats> g_phases(2);
Time g_switchTime;
Time g_measureStart;

void
SliceAllocationTrace(Time now,
                     const std::vector<uint32_t>& quotas,
                     const std::vector<uint32_t>& used)
{
    if (now < g_measureStart)
    {
        return;
    }
    auto& p = g_phases[now < g_switchTime ? 0 : 1];
    if (p.slots == 0)
    {
        p.usedSum.assign(quotas.size(), 0);
        p.overQuota.assign(quotas.size(), 0);
        p.firstQuota = quotas;
    }
    ++p.slots;
    for (size_t s = 0; s < quotas.size(); ++s)
    {
        p.usedSum[s] += used[s];
        p.overQuota[s] += used[s] > quotas[s] ? 1 : 0;
    }
}

/// Convert quota shares to RBG counts that sum to at most numRbg
std::vector<uint32_t>
SharesToRbgs(const std::vector<double>& shares, uint32_t numRbg)
{
    std::vector<uint32_t> rbgs;
    for (double share : shares)
    {
        rbgs.push_back(static_cast<uint32_t>(std::floor(share * numRbg)));
    }
    return rbgs;
}

} // namespace

int
main(int argc, char* argv[])
{
    double distance = 50.0;
    double txPowerDbm = 30.0;
    double rateMbps = 100.0;
    uint32_t packetSize = 1000;
    Time appStart = Seconds(0.4);
    Time phaseDuration = Seconds(1.0);
    bool logging = false;

    CommandLine cmd(__FILE__);
    cmd.AddValue("distance", "gNB-UE distance (m)", distance);
    cmd.AddValue("txPower", "gNB TX power (dBm)", txPowerDbm);
    cmd.AddValue("rate", "Offered DL rate per UE (Mbps)", rateMbps);
    cmd.AddValue("phaseDuration", "Duration of each quota phase", phaseDuration);
    cmd.AddValue("logging", "Enable scheduler debug logging", logging);
    cmd.Parse(argc, argv);

    if (logging)
    {
        LogComponentEnable("NrMacSchedulerOfdmaSlicedPf", LOG_LEVEL_DEBUG);
    }

    const uint32_t numSlices = 3;
    g_measureStart = appStart + MilliSeconds(100);
    g_switchTime = g_measureStart + phaseDuration;
    const Time simTime = g_switchTime + phaseDuration;

    Config::SetDefault("ns3::NrRlcUm::MaxTxBufferSize", UintegerValue(999999999));

    NodeContainer gnbNodes;
    gnbNodes.Create(1);
    NodeContainer ueNodes;
    ueNodes.Create(numSlices);

    MobilityHelper mobility;
    mobility.SetMobilityModel("ns3::ConstantPositionMobilityModel");
    mobility.Install(gnbNodes);
    mobility.Install(ueNodes);
    gnbNodes.Get(0)->GetObject<MobilityModel>()->SetPosition(Vector(0, 0, 10));
    for (uint32_t i = 0; i < numSlices; ++i)
    {
        const double angle = 2 * M_PI * i / numSlices;
        ueNodes.Get(i)->GetObject<MobilityModel>()->SetPosition(
            Vector(distance * std::cos(angle), distance * std::sin(angle), 1.5));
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

    CcBwpCreator ccBwpCreator;
    CcBwpCreator::SimpleOperationBandConf bandConf(3.5e9, 20e6, 1);
    OperationBandInfo band = ccBwpCreator.CreateOperationBandContiguousCc(bandConf);
    auto channelHelper = CreateObject<NrChannelHelper>();
    channelHelper->ConfigureFactories("UMi", "LOS", "ThreeGpp");
    channelHelper->SetPathlossAttribute("ShadowingEnabled", BooleanValue(false));
    channelHelper->AssignChannelsToBands({band});
    BandwidthPartInfoPtrVector allBwps = CcBwpCreator::GetAllBwps({band});

    NetDeviceContainer gnbDevs = nrHelper->InstallGnbDevice(gnbNodes, allBwps);
    NetDeviceContainer ueDevs = nrHelper->InstallUeDevice(ueNodes, allBwps);
    nrHelper->AssignStreams({.gnbDevs = gnbDevs, .ueDevs = ueDevs});

    auto gnbPhy = NrHelper::GetGnbPhy(gnbDevs.Get(0), 0);
    gnbPhy->SetAttribute("Numerology", UintegerValue(1));
    gnbPhy->SetAttribute("TxPower", DoubleValue(txPowerDbm));

    auto scheduler =
        DynamicCast<NrMacSchedulerOfdmaSlicedPf>(NrHelper::GetScheduler(gnbDevs.Get(0), 0));
    NS_ABORT_MSG_IF(!scheduler, "gNB scheduler is not NrMacSchedulerOfdmaSlicedPf");
    scheduler->TraceConnectWithoutContext("SliceAllocation",
                                          MakeCallback(&SliceAllocationTrace));

    auto [remoteHost, remoteHostAddr] = epcHelper->SetupRemoteHost("100Gb/s", 2500, Seconds(0));
    InternetStackHelper internet;
    internet.Install(ueNodes);
    Ipv4InterfaceContainer ueIfaces = epcHelper->AssignUeIpv4Address(ueDevs);
    nrHelper->AttachToClosestGnb(ueDevs, gnbDevs);

    // Quotas need the RBG count, known once the PHY is configured (numRbPerRbg = 1).
    // The cell (and thus the PHY RB count) is otherwise configured only at attachment time.
    // AttachToClosestGnb() may already have configured it.
    auto gnbDev = DynamicCast<NrGnbNetDevice>(gnbDevs.Get(0));
    if (!gnbDev->IsCellConfigured())
    {
        gnbDev->ConfigureCell();
    }
    const uint32_t numRbg = gnbPhy->GetRbNum();
    NS_ABORT_MSG_IF(numRbg == 0, "gNB PHY has no RBs configured");
    const auto quotasA = SharesToRbgs({0.5, 0.3, 0.2}, numRbg);
    const auto quotasB = SharesToRbgs({0.2, 0.3, 0.5}, numRbg);
    scheduler->SetSliceQuotas(quotasA);
    Simulator::Schedule(g_switchTime, [=] { scheduler->SetSliceQuotas(quotasB); });

    // RNTIs are assigned at attachment; map UE i to slice i before traffic starts.
    Simulator::Schedule(appStart - MilliSeconds(100), [=] {
        for (uint32_t i = 0; i < ueDevs.GetN(); ++i)
        {
            const uint16_t rnti = DynamicCast<NrUeNetDevice>(ueDevs.Get(i))->GetRrc()->GetRnti();
            NS_ABORT_MSG_IF(rnti == 0, "UE " << i << " is not attached yet");
            scheduler->SetUeSlice(rnti, i);
        }
    });

    const uint16_t port = 1234;
    ApplicationContainer servers;
    ApplicationContainer clients;
    UdpClientHelper client;
    client.SetAttribute("MaxPackets", UintegerValue(0xFFFFFFFF));
    client.SetAttribute("PacketSize", UintegerValue(packetSize));
    client.SetAttribute("Interval", TimeValue(Seconds(packetSize * 8.0 / (rateMbps * 1e6))));
    for (uint32_t i = 0; i < ueNodes.GetN(); ++i)
    {
        servers.Add(UdpServerHelper(port).Install(ueNodes.Get(i)));
        client.SetAttribute(
            "Remote",
            AddressValue(addressUtils::ConvertToSocketAddress(ueIfaces.GetAddress(i), port)));
        clients.Add(client.Install(remoteHost));
    }
    servers.Start(appStart);
    clients.Start(appStart);

    // Received-packet snapshots at the phase boundaries
    std::vector<std::vector<uint64_t>> rx(3, std::vector<uint64_t>(numSlices, 0));
    const std::vector<Time> marks{g_measureStart, g_switchTime, simTime};
    for (size_t m = 0; m < marks.size(); ++m)
    {
        Simulator::Schedule(marks[m] - NanoSeconds(1), [&rx, &servers, m] {
            for (uint32_t i = 0; i < servers.GetN(); ++i)
            {
                rx[m][i] = DynamicCast<UdpServer>(servers.Get(i))->GetReceived();
            }
        });
    }

    Simulator::Stop(simTime);
    Simulator::Run();

    std::cout << std::fixed << std::setprecision(3);
    std::cout << "DL RBGs: " << numRbg << ", phase duration: " << phaseDuration.As(Time::S)
              << "\n";
    bool ok = true;
    for (size_t ph = 0; ph < 2; ++ph)
    {
        const auto& p = g_phases[ph];
        const auto& quotas = ph == 0 ? quotasA : quotasB;
        std::cout << "\nPhase " << ph + 1 << " (" << p.slots << " slots), first-slot quotas:";
        for (auto q : p.firstQuota)
        {
            std::cout << " " << q;
        }
        std::cout << "\n  slice  quota  meanUsedRBG  overQuotaSlots  tput[Mbps]  share\n";
        double totalTput = 0;
        std::vector<double> tput(numSlices);
        for (uint32_t s = 0; s < numSlices; ++s)
        {
            tput[s] = (rx[ph + 1][s] - rx[ph][s]) * packetSize * 8.0 / phaseDuration.GetSeconds() /
                      1e6;
            totalTput += tput[s];
        }
        for (uint32_t s = 0; s < numSlices; ++s)
        {
            const double meanUsed = p.slots ? double(p.usedSum[s]) / p.slots : 0;
            std::cout << "  " << std::setw(5) << s << std::setw(7) << quotas[s] << std::setw(13)
                      << meanUsed << std::setw(16) << p.overQuota[s] << std::setw(12) << tput[s]
                      << std::setw(7) << (totalTput > 0 ? tput[s] / totalTput : 0) << "\n";
            ok &= p.overQuota[s] == 0;
        }
        ok &= p.firstQuota == quotas;
    }
    std::cout << "\nRESULT: " << (ok ? "PASS" : "FAIL")
              << " (no slot over quota, new quotas applied from the first slot)\n";

    Simulator::Destroy();
    return ok ? 0 : 1;
}
