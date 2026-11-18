// SPDX-License-Identifier: GPL-2.0-only

#ifndef TRACE_POISSON_CLIENT_H
#define TRACE_POISSON_CLIENT_H

#include "ns3/address.h"
#include "ns3/application.h"
#include "ns3/event-id.h"
#include "ns3/nstime.h"
#include "ns3/random-variable-stream.h"
#include "ns3/traced-callback.h"

#include <vector>

namespace ns3
{

class Packet;
class Socket;

/**
 * @ingroup nr-slicing
 * @brief UDP source whose packets arrive as a Poisson process with a per-epoch rate.
 *
 * Time is split into epochs of fixed duration starting at the epoch origin. During epoch k
 * packets of fixed size are sent with exponential inter-arrival times so that the mean bit
 * rate equals rates[k]. At every epoch boundary the pending inter-arrival is redrawn with the
 * new rate, which is exact for a piecewise-constant Poisson process (memorylessness). After
 * the last epoch nothing is sent.
 *
 * Every packet carries a SeqTsSizeHeader (sequence number, send time, total size), so a
 * PacketSink with EnableSeqTsSizeHeader=true can measure the per-packet delay.
 */
class TracePoissonClient : public Application
{
  public:
    /**
     * @brief Get the type id
     * @return the type id of the class
     */
    static TypeId GetTypeId();

    TracePoissonClient();
    ~TracePoissonClient() override;

    /**
     * @brief Set the epoch grid and the mean bit rate of every epoch.
     * @param origin start time of epoch 0
     * @param epochDuration duration of each epoch
     * @param ratesBps mean offered bit rate (bit/s) of each epoch, including headers
     */
    void SetRateSchedule(Time origin, Time epochDuration, const std::vector<double>& ratesBps);

    /**
     * @brief Assign a fixed random variable stream number.
     * @param stream first stream index to use
     * @return the number of stream indices assigned
     */
    int64_t AssignStreams(int64_t stream) override;

    /**
     * TracedCallback signature for a transmitted packet.
     *
     * @param [in] packet the packet, including its SeqTsSizeHeader
     */
    typedef void (*TxTracedCallback)(Ptr<const Packet> packet);

  protected:
    void DoDispose() override;

  private:
    void StartApplication() override;
    void StopApplication() override;

    /**
     * @brief Index of the epoch containing the current time.
     * @return the epoch index, or -1 before the origin
     */
    int64_t CurrentEpoch() const;

    /// Handle an epoch boundary: redraw the next arrival with the new rate
    void OnEpochBoundary();
    /// Draw the next inter-arrival time and schedule Send() if it falls in this epoch
    void ScheduleNextArrival();
    /// Send one packet and schedule the next one
    void Send();

    Address m_peer;                                ///< Destination address
    uint32_t m_packetSize{0};                      ///< Total UDP payload size (bytes)
    Ptr<Socket> m_socket;                          ///< UDP socket
    Ptr<ExponentialRandomVariable> m_interArrival; ///< Unit-mean inter-arrival variable
    Time m_origin;                                 ///< Start of epoch 0
    Time m_epochDuration;                          ///< Epoch duration
    std::vector<double> m_ratesBps;                ///< Mean bit rate per epoch
    EventId m_sendEvent;                           ///< Next packet transmission
    EventId m_epochEvent;                          ///< Next epoch boundary
    uint32_t m_seq{0};                             ///< Next sequence number
    TracedCallback<Ptr<const Packet>> m_txTrace;   ///< Transmitted packets
};

} // namespace ns3

#endif // TRACE_POISSON_CLIENT_H
