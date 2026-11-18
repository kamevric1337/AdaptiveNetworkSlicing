// SPDX-License-Identifier: GPL-2.0-only

#include "trace-poisson-client.h"

#include "ns3/address-utils.h"
#include "ns3/double.h"
#include "ns3/log.h"
#include "ns3/packet.h"
#include "ns3/seq-ts-size-header.h"
#include "ns3/simulator.h"
#include "ns3/socket-factory.h"
#include "ns3/socket.h"
#include "ns3/uinteger.h"

#include <cmath>

namespace ns3
{

NS_LOG_COMPONENT_DEFINE("TracePoissonClient");
NS_OBJECT_ENSURE_REGISTERED(TracePoissonClient);

TypeId
TracePoissonClient::GetTypeId()
{
    static TypeId tid =
        TypeId("ns3::TracePoissonClient")
            .SetParent<Application>()
            .SetGroupName("NrSlicing")
            .AddConstructor<TracePoissonClient>()
            .AddAttribute("Remote",
                          "Destination address (InetSocketAddress)",
                          AddressValue(),
                          MakeAddressAccessor(&TracePoissonClient::m_peer),
                          MakeAddressChecker())
            .AddAttribute("PacketSize",
                          "Total UDP payload size in bytes, SeqTsSizeHeader included",
                          UintegerValue(1000),
                          MakeUintegerAccessor(&TracePoissonClient::m_packetSize),
                          MakeUintegerChecker<uint32_t>(32))
            .AddTraceSource("Tx",
                            "A packet was sent",
                            MakeTraceSourceAccessor(&TracePoissonClient::m_txTrace),
                            "ns3::TracePoissonClient::TxTracedCallback");
    return tid;
}

TracePoissonClient::TracePoissonClient()
    : m_interArrival(CreateObject<ExponentialRandomVariable>())
{
    NS_LOG_FUNCTION(this);
    m_interArrival->SetAttribute("Mean", DoubleValue(1.0));
}

TracePoissonClient::~TracePoissonClient()
{
    NS_LOG_FUNCTION(this);
}

void
TracePoissonClient::SetRateSchedule(Time origin,
                                    Time epochDuration,
                                    const std::vector<double>& ratesBps)
{
    NS_LOG_FUNCTION(this << origin << epochDuration << ratesBps.size());
    NS_ABORT_MSG_IF(!epochDuration.IsStrictlyPositive(), "Epoch duration must be positive");
    m_origin = origin;
    m_epochDuration = epochDuration;
    m_ratesBps = ratesBps;
}

int64_t
TracePoissonClient::AssignStreams(int64_t stream)
{
    m_interArrival->SetStream(stream);
    return 1;
}

void
TracePoissonClient::DoDispose()
{
    m_socket = nullptr;
    Application::DoDispose();
}

int64_t
TracePoissonClient::CurrentEpoch() const
{
    const Time now = Simulator::Now();
    if (now < m_origin)
    {
        return -1;
    }
    return (now - m_origin).GetInteger() / m_epochDuration.GetInteger();
}

void
TracePoissonClient::StartApplication()
{
    NS_LOG_FUNCTION(this);
    NS_ABORT_MSG_IF(m_ratesBps.empty(), "SetRateSchedule() was not called");
    if (!m_socket)
    {
        m_socket = Socket::CreateSocket(GetNode(), TypeId::LookupByName("ns3::UdpSocketFactory"));
        NS_ABORT_MSG_IF(m_socket->Bind() == -1, "Failed to bind socket");
        m_socket->Connect(m_peer);
        m_socket->SetRecvCallback(MakeNullCallback<void, Ptr<Socket>>());
    }
    const int64_t epoch = CurrentEpoch();
    const Time nextBoundary = m_origin + m_epochDuration * (epoch + 1);
    m_epochEvent = Simulator::Schedule(nextBoundary - Simulator::Now(),
                                       &TracePoissonClient::OnEpochBoundary,
                                       this);
    ScheduleNextArrival();
}

void
TracePoissonClient::StopApplication()
{
    NS_LOG_FUNCTION(this);
    m_sendEvent.Cancel();
    m_epochEvent.Cancel();
    if (m_socket)
    {
        m_socket->Close();
    }
}

void
TracePoissonClient::OnEpochBoundary()
{
    NS_LOG_FUNCTION(this);
    m_sendEvent.Cancel();
    if (CurrentEpoch() >= static_cast<int64_t>(m_ratesBps.size()))
    {
        return; // schedule exhausted
    }
    m_epochEvent =
        Simulator::Schedule(m_epochDuration, &TracePoissonClient::OnEpochBoundary, this);
    ScheduleNextArrival();
}

void
TracePoissonClient::ScheduleNextArrival()
{
    const int64_t epoch = CurrentEpoch();
    if (epoch < 0 || epoch >= static_cast<int64_t>(m_ratesBps.size()))
    {
        return;
    }
    const double rate = m_ratesBps[epoch];
    if (rate <= 0)
    {
        return; // idle until the next boundary
    }
    const Time interArrival = Seconds(m_interArrival->GetValue() * m_packetSize * 8.0 / rate);
    const Time nextBoundary = m_origin + m_epochDuration * (epoch + 1);
    if (Simulator::Now() + interArrival < nextBoundary)
    {
        m_sendEvent = Simulator::Schedule(interArrival, &TracePoissonClient::Send, this);
    }
    // Otherwise OnEpochBoundary() redraws with the next epoch's rate.
}

void
TracePoissonClient::Send()
{
    SeqTsSizeHeader header;
    header.SetSeq(m_seq++);
    header.SetSize(m_packetSize);
    NS_ABORT_IF(m_packetSize < header.GetSerializedSize());
    Ptr<Packet> packet = Create<Packet>(m_packetSize - header.GetSerializedSize());
    packet->AddHeader(header);
    m_txTrace(packet);
    m_socket->Send(packet);
    ScheduleNextArrival();
}

} // namespace ns3
